"""Build small .3mf packages for tests (a 3MF is a zip: _rels, [Content_Types].xml, 3D/3dmodel.model, textures)."""
import io
import zipfile

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
MAT = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"

QUAD = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]


def make_3mf(png=None, texture_name="Hull%20Plate.png", unit="millimeter", item_transform=None,
             with_texture=True, extra_parts=None, body=None):
    """One square (2 triangles) with a texture group + one triangle block with a base colour."""
    verts = "".join('<vertex x="%s" y="%s" z="%s"/>' % v for v in QUAD)
    if body is None:
        body = f"""
  <resources>
    <basematerials id="1"><base name="Red paint" displaycolor="#FF0000FF"/><base name="Blue paint" displaycolor="#0000FF80"/></basematerials>
    {'<m:texture2d id="2" path="/3D/Texture/%s" contenttype="image/png" tilestyleu="wrap" tilestylev="clamp"/>' % texture_name if with_texture else ''}
    {'<m:texture2dgroup id="3" texid="2"><m:tex2coord u="0" v="0"/><m:tex2coord u="1" v="0"/><m:tex2coord u="1" v="1"/><m:tex2coord u="0" v="1"/></m:texture2dgroup>' if with_texture else ''}
    <object id="10" name="Plate" type="model">
      <mesh>
        <vertices>{verts}</vertices>
        <triangles>
          {'<triangle v1="0" v2="1" v3="2" pid="3" p1="0" p2="1" p3="2"/><triangle v1="0" v2="2" v3="3" pid="3" p1="0" p2="2" p3="3"/>' if with_texture else ''}
          <triangle v1="0" v2="1" v3="3" pid="1" p1="1"/>
          <triangle v1="1" v2="1" v3="2"/>
        </triangles>
      </mesh>
    </object>
    <object id="11" type="model"><components><component objectid="10" transform="1 0 0 0 1 0 0 0 1 50 0 0"/></components></object>
  </resources>
  <build><item objectid="11"@@T@@/></build>""".replace("@@T@@", (' transform="%s"' % item_transform) if item_transform else "")
    xml = f'<?xml version="1.0" encoding="UTF-8"?><model unit="{unit}" xmlns="{CORE}" xmlns:m="{MAT}"><metadata name="Title">Test</metadata>{body}</model>'
    rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("_rels/.rels", rels)
        z.writestr("[Content_Types].xml", "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>")
        z.writestr("3D/3dmodel.model", xml)
        if with_texture and png is not None:
            z.writestr("3D/Texture/" + texture_name, png)       # the entry name keeps the %20, as slicers write it
        for k, v in (extra_parts or {}).items():
            z.writestr(k, v)
    return buf.getvalue()
