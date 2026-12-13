#!/usr/bin/env python3
"""build_vsix.py -- package the chipRSI extension as a .vsix without npm/vsce.

Copies ../chiprsi.py (the one source of the CLI) into the package, so the extension and the CLI never drift.
    python3 build_vsix.py            -> chiprsi-<version>.vsix next to this file
    code --install-extension chiprsi-<version>.vsix
"""
import json, os, zipfile
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ["package.json", "extension.js", "README.md", "bin/chiprsi", "bin/chiprsi.cmd"]

pkg = json.load(open(os.path.join(HERE, "package.json")))
out = os.path.join(HERE, "%s-%s.vsix" % (pkg["name"], pkg["version"]))

manifest = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>{display}</DisplayName>
    <Description xml:space="preserve">{desc}</Description>
    <Categories>Other</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
    </Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code" /></Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
  </Assets>
</PackageManifest>
""".format(name=pkg["name"], version=pkg["version"], publisher=pkg["publisher"], display=escape(pkg["displayName"]),
           desc=escape(pkg["description"]), engine=pkg["engines"]["vscode"])

types = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".py" ContentType="text/x-python" />
  <Default Extension=".cmd" ContentType="text/plain" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
  <Override PartName="/extension/bin/chiprsi" ContentType="text/plain" />
</Types>
"""


def add(z, arc, data, mode=0o644):
    zi = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
    zi.external_attr = (0o100000 | mode) << 16
    zi.compress_type = zipfile.ZIP_DEFLATED
    z.writestr(zi, data)


with zipfile.ZipFile(out, "w") as z:
    add(z, "[Content_Types].xml", types)
    add(z, "extension.vsixmanifest", manifest)
    for f in FILES:
        add(z, "extension/" + f, open(os.path.join(HERE, f), "rb").read(), 0o755 if f == "bin/chiprsi" else 0o644)
    add(z, "extension/chiprsi.py", open(os.path.join(HERE, "..", "chiprsi.py"), "rb").read(), 0o755)
print(out)
