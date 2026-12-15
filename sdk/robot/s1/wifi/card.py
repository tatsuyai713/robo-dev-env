"""Offline S1 recovery. Only access a user-selected card on the PC."""
import argparse
import os
from pathlib import Path
import stat
import subprocess


def update(root, action):
    marker = root / 'S1SAFE.TXT'
    try:
        info = marker.lstat()
    except FileNotFoundError:
        if action in ('restore', 'pause'):
            with marker.open('xb') as f:
                os.fsync(f.fileno())
    else:
        if not stat.S_ISREG(info.st_mode) or info.st_size:
            raise ValueError('既存の S1SAFE.TXT は空の通常ファイルではないため変更しません。')
        if action == 'resume':
            marker.unlink()
    return marker.exists()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['restore','restore-check','pause','resume'])
    parser.add_argument('card', type=Path, nargs='?')
    args = parser.parse_args()
    if not args.card:
        parser.error('FAT32 microSD のマウント先を指定してください。例 ./sdk/s1 restore /media/user/S1\n'
                     'カード直下の空ファイル S1SAFE.TXT で SDK 起動を抑止します。USB 保守は --usb を明示してください。')
    try:
        root = args.card.resolve(strict=True)
        if root == Path('/') or not root.is_mount():
            raise ValueError('カードのマウント先の最上位を指定してください。')
        fs = subprocess.check_output(['findmnt','-n','-o','FSTYPE','--mountpoint',str(root)], text=True)
        if fs.strip() != 'vfat':
            raise ValueError('FAT32 のカードを指定してください。')
        safe = update(root, args.action)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print('S1SAFE.TXT あり。SDK の自動起動を抑止します。' if safe else 'S1SAFE.TXT なし。カードによる起動抑止はありません。')
    print('新版導入済みの機体で有効です。カードを安全に取り外し、機体の電源を切った状態で挿入して起動してください。')


if __name__ == '__main__':
    main()
