"""Read only FAT32 directory metadata. No mount, file payload or external commands."""


def s1_card_safe(card):
    def num(data, offset, size=4):
        return int.from_bytes(data[offset:offset + size], 'little')

    def sector(lba):
        if lba < 0 or lba >= 2**32:
            raise ValueError('invalid SD offset')
        card.seek(lba * 512)
        data = card.read(512)
        if len(data) != 512:
            raise ValueError('short SD read')
        return data

    def check(start):
        boot = sector(start)
        if boot[82:90] != b'FAT32   ' or num(boot, 11, 2) != 512:
            return False
        size, copies = boot[13], boot[16]
        reserved, length = num(boot, 14, 2), num(boot, 36)
        total = num(boot, 32)
        if size not in (1, 2, 4, 8, 16, 32, 64, 128) or copies not in (1, 2):
            raise ValueError('invalid FAT geometry')
        fat = start + reserved
        first = fat + copies * length
        cluster = num(boot, 44)
        seen = set()
        # Bound all reads even if the allocation chain is corrupt.
        while cluster < 0x0ffffff8:
            base = first + (cluster - 2) * size
            if (cluster < 2 or cluster in seen or len(seen) >= 32 or
                    cluster >= length * 128 or base + size > start + total):
                raise ValueError('invalid FAT root chain')
            seen.add(cluster)
            for block in range(base, base + size):
                data = sector(block)
                for pos in range(0, 512, 32):
                    if data[pos] == 0:
                        return False
                    if data[pos:pos+11] == b'S1SAFE  TXT' and not data[pos+11] & 0x18:
                        return True
            cluster = num(sector(fat + cluster // 128), cluster % 128 * 4) & 0x0fffffff
        return False

    mbr = sector(0)
    if mbr[510:] != b'\x55\xaa':
        return False
    if mbr[82:90] == b'FAT32   ':
        return check(0)
    for offset in range(446, 510, 16):
        kind = mbr[offset + 4]
        if kind == 0xee:
            header = sector(1)
            if header[:8] != b'EFI PART' or num(header, 84) != 128:
                continue
            table = num(header, 72, 8)
            for idx in range(min(num(header, 80), 16)):
                entry = sector(table + idx // 4)[idx % 4 * 128:]
                if any(entry[:16]) and check(num(entry, 32, 8)):
                    return True
        elif kind in (0x0b, 0x0c) and check(num(mbr, offset + 8)):
            return True
    return False


def s1_safe_boot():
    import os
    import time
    for attempt in range(5):
        if os.path.exists('/data/sdk.disabled') or os.path.isfile('/sdcard/S1SAFE.TXT'):
            return True
        if os.path.exists('/sys/block/mmcblk1/device/type'):
            with open('/sys/block/mmcblk1/device/type') as device:
                if device.read().strip() != 'SD':
                    return True
            with open('/dev/block/mmcblk1', 'rb', buffering=0) as card:
                return s1_card_safe(card)
        time.sleep(0.2)
    return False
