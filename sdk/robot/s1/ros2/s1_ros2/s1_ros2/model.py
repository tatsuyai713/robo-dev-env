"""Expand upstream S1 geometry with its COLLADA material bindings for RViz."""
from xml.etree import ElementTree as ET
import xacro


def description(path, use_mesh_materials=True):
    xml = xacro.process_file(str(path)).toxml()
    if not use_mesh_materials:
        return xml
    root = ET.fromstring(xml)
    for link in root.findall('link'):
        visuals = link.findall('visual')
        # RViz falls back to the first visual's material for an unnamed visual.
        # The upstream wheel's first visual is a small copper-coloured bolt.
        meshes = [v for v in visuals if v.find('geometry/mesh') is not None]
        for visual in meshes:
            for material in visual.findall('material'):
                visual.remove(material)
            mesh = visual.find("geometry/mesh")
            uri = mesh.get("filename")
            if link.get("name").endswith("_led_link"):
                # The overlay provides the actual requested colour, including off phases.
                material = ET.SubElement(visual, "material", name="s1_off_" + visual.get("name"))
                ET.SubElement(material, "color", rgba="0.055 0.065 0.07 1")
            elif link.get("name") == "intelligent_controller_link":
                material = ET.SubElement(visual, "material", name="rviz_top_" + visual.get("name"))
                ET.SubElement(material, "texture", filename=uri.rsplit("/",1)[0]+"/TOP_Base_Color.png")
            else:
                mesh.set("filename", uri.replace("/meshes/", "/rviz_meshes/"))
        if meshes and visuals[0] not in meshes:
            link.remove(meshes[0])
            link.insert(list(link).index(visuals[0]), meshes[0])
    return ET.tostring(root, encoding='unicode')
