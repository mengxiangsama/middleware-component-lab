from collections import Counter
from pathlib import Path
import sys

from lxml import etree

parser = etree.XMLParser(load_dtd=False, no_network=True, resolve_entities=False)
schema = etree.XMLSchema(etree.parse(str(Path(__file__).with_name("manifest.xsd")), parser))
ns = {"w": "urn:lab:dispatch"}
good = b'''<manifest xmlns="urn:lab:dispatch">
<dock id="east"/><dock id="west"/>
<parcel dock="east" tracking="000021" units="2"/>
<parcel dock="west" tracking="000021" units="5"/>
</manifest>'''


def verify(body):
    doc = etree.fromstring(body, parser)
    schema.assertValid(doc)
    totals = Counter()
    for row in doc.xpath("w:parcel", namespaces=ns):
        totals[row.get("dock")] += int(row.get("units"))
    return dict(totals)


published = {"east": 1}
for bad, expectation in [
    (good.replace(b'dock="west"', b'dock="north"'), "parcelDock"),
    (good.replace(b'dock="west"', b'dock="east"'), "parcelKey"),
    (good.replace(b'id="west"', b'id="east"'), "dockKey"),
]:
    try:
        published = verify(bad)
    except etree.DocumentInvalid as exc:
        assert expectation in str(exc.error_log), exc.error_log
    else:
        raise AssertionError("invalid reference or duplicate accepted")
    assert published == {"east": 1}
# Same dock and same tracking number after a downstream trim.
padded = good.replace(b'dock="west" tracking="000021"', b'dock="east" tracking="000021 "')
invalid = [
    padded,
    good.replace(b'000021', b''),
    good.replace(b'000021', b'   '),
    good.replace(b'000021', b'000&#x9;021'),
    good.replace(b'000021', b'000021&#xA0;'),
    good.replace(b'000021', b'000&#x200B;021'),
    good.replace(b'east', b''),
    good.replace(b'east', b' east'),
    good.replace(b'dock="west"', b'dock="west "'),
]
for bad in invalid:
    try:
        published = verify(bad)
    except etree.DocumentInvalid as exc:
        assert any(item.type_name == "SCHEMAV_CVC_PATTERN_VALID"
                   for item in exc.error_log), exc.error_log
    else:
        raise AssertionError("invalid identity accepted")
    assert published == {"east": 1}

distinct = good.replace(b'dock="west" tracking="000021"', b'dock="east" tracking="21"')
assert verify(distinct) == {"east": 7}
print("9 invalid identities blocked; old east=1; same dock 000021 and 21 distinct")
published = verify(good)
assert published == {"east": 2, "west": 5}
print(f"Python={sys.version.split()[0]} lxml={etree.LXML_VERSION} libxml2={etree.LIBXML_VERSION}")
print("3 invalid manifests rejected; old east=1 retained; good east=2 west=5 total=7")
assert verify(good) == published
