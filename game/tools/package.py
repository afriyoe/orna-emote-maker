import xml.dom.minidom, pathlib, uuid
src = pathlib.Path("src")
def item(cls, name, source=None, children=""):
    ref = "RBX" + uuid.uuid4().hex.upper()
    body = f'<string name="Name">{name}</string>'
    if source is not None:
        assert "]]>" not in source
        body += f'<ProtectedString name="Source"><![CDATA[{source}]]></ProtectedString>'
    if cls == "ScreenGui":
        body += '<bool name="ResetOnSpawn">false</bool><bool name="IgnoreGuiInset">true</bool>'
    return f'<Item class="{cls}" referent="{ref}"><Properties>{body}</Properties>{children}</Item>'
gui = item("ScreenGui", "OrnaShowcaseGui", children=item("LocalScript", "Client", (src/"Client.lua").read_text()))
cfg = item("ModuleScript", "Config", (src/"Config.lua").read_text()) + item("ModuleScript", "Locations", (src/"Locations.lua").read_text())
root = item("Script", "OrnaShowcase", (src/"Server.lua").read_text(), cfg + gui)
xmlt = f'<roblox xmlns:xmime="http://www.w3.org/2005/05/xmlmime" version="4">{root}</roblox>'
xml.dom.minidom.parseString(xmlt)
pathlib.Path("ORNA KUY Dance Showcase.rbxmx").write_text(xmlt)
print("ok", len(xmlt))
