"""Build an RViz display copy; leave upstream geometry, UVs and images intact."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET
import shutil

ET.register_namespace('', 'http://www.collada.org/2005/11/COLLADASchema')


def srgb(value):
    return 12.92*value if value <= .0031308 else 1.055*value**(1/2.4)-.055


def generate(path, dest):
    tree = ET.parse(path)
    # Ogre uses COLOR in place of material diffuse. Ignore the unbound
    # black and white masks exported by Blender, preserving all other attribute indices.
    for group in tree.findall('.//{*}triangles'):
        color = group.find("{*}input[@semantic='COLOR']")
        if color is None:
            continue
        index = int(color.get('offset'))
        offsets = [int(i.get('offset')) for i in group.findall('{*}input')]
        if index != max(offsets) or offsets.count(index) != 1:
            raise ValueError(path)
        group.remove(color)
        values = group.find('{*}p')
        ids = values.text.split()
        if len(ids) != int(group.get('count')) * 3 * (index+1):
            raise ValueError(path)
        del ids[index::index+1]
        values.text = ' '.join(ids)
    # Blender exports linear diffuse values. RViz's default Ogre display
    # expects display RGB and uses half the ambient colour for fill light.
    for effect in tree.findall('.//{*}effect'):
        diffuse = effect.find('.//{*}diffuse/{*}color')
        if diffuse is None:
            continue
        r,g,b,a = map(float, diffuse.text.split())
        diffuse.text = ' '.join(f'{v:.7g}' for v in (srgb(r),srgb(g),srgb(b),a))
        ambient = effect.find('.//{*}ambient/{*}color')
        if ambient is not None:
            ambient.text = diffuse.text
    tree.write(dest, encoding='utf-8', xml_declaration=True)


if __name__ == '__main__':
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True, parents=True)
    for path in Path(__file__).with_name('meshes').iterdir():
        if path.suffix == '.dae':
            generate(path, out/path.name)
        elif path.suffix == '.png':
            shutil.copyfile(path, out/path.name)
