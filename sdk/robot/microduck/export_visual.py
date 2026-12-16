"""Convert the pinned Pollen Robotics walk MJCF to a TF-driven visual URDF."""
import math
from pathlib import Path
import xml.etree.ElementTree as ET

SOURCE = Path("/robo-dev-env/dev-env/vendor/microduck_rl/src/mjlab_microduck/robot/microduck")


def origin(element, source):
    w, x, y, z = map(float, source.get("quat", "1 0 0 0").split())
    norm = math.sqrt(w*w+x*x+y*y+z*z)
    w, x, y, z = (a/norm for a in (w, x, y, z))
    pitch = 2*(w*y-z*x)
    if abs(pitch) > 1-1e-10:
        angles = (0, math.copysign(math.pi/2, pitch), 2*math.atan2(z, w))
    else:
        angles = (math.atan2(2*(w*x+y*z), 1-2*(x*x+y*y)), math.asin(pitch),
                  math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z)))
    ET.SubElement(element, "origin", xyz=source.get("pos", "0 0 0"), rpy=" ".join(map(str, angles)))


def export():
    root = ET.parse(SOURCE/"robot_walk_backlash.xml")
    colors = {m.get("name"): m.attrib["rgba"] for m in root.findall(".//material[@rgba]")}
    robot = ET.Element("robot", name="microduck")
    robot.append(ET.Comment(" Visual conversion of Pollen Robotics microduck_rl, robot_walk_backlash.xml. See LICENSE-MODELS.md for STL terms. "))
    for body in root.findall(".//worldbody//body"):
        link = ET.SubElement(robot, "link", name=body.attrib["name"])
        for i, geom in enumerate(body.findall("geom[@class='visual']")):
            visual = ET.SubElement(link, "visual")
            origin(visual, geom)
            filename = "assets/" + geom.attrib["mesh"] + ".stl"
            if not (SOURCE/filename).is_file():
                raise FileNotFoundError(filename)
            ET.SubElement(ET.SubElement(visual, "geometry"), "mesh", filename=filename)
            material = ET.SubElement(visual, "material", name=f"{body.get('name')}_{i}")
            ET.SubElement(material, "color", rgba=colors[geom.attrib["material"]])
        for child in body.findall("body"):
            hinge = child.find("joint")
            joint = ET.SubElement(robot, "joint", name=hinge.attrib["name"], type="continuous")
            ET.SubElement(joint, "parent", link=body.attrib["name"])
            ET.SubElement(joint, "child", link=child.attrib["name"])
            origin(joint, child)
            ET.SubElement(joint, "axis", xyz=hinge.attrib["axis"])
    ET.indent(robot)
    ET.ElementTree(robot).write(Path(__file__).with_name("microduck.urdf"), encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    export()
