from pathlib import Path
import unittest

from lxml import etree

HERE = Path(__file__).resolve().parent


def xml(name):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    return etree.parse(str(HERE / name), parser).getroot()


def transform(warehouse, mappings=None):
    if mappings is None:
        mappings = xml("mappings.xml")
    manifest = xml("carriers.xml")
    if mappings.tag != "mappings" or manifest.tag != "{urn:lab:carrier-manifest}manifest":
        raise ValueError("unexpected XML document root")
    batch = etree.Element("batch")
    batch.extend([mappings, manifest])
    xsl = etree.XSLT(xml("unify.xsl"), access_control=etree.XSLTAccessControl.DENY_ALL)
    return xsl(batch, warehouse=etree.XSLT.strparam(warehouse)).getroot()


class CarrierTransformTest(unittest.TestCase):
    def test_carrier_and_status_are_one_key(self):
        result = transform("HZ-01")
        self.assertEqual(result.get("warehouse"), "HZ-01")
        self.assertEqual([node.attrib for node in result.findall("accepted")], [
            {"tracking": "000401", "carrier": "carrier-a", "status": "ACCEPTED"},
            {"tracking": "000402", "carrier": "carrier-b", "status": "DELIVERED"},
        ])
        self.assertEqual([node.attrib for node in result.findall("unmapped")], [
            {"tracking": "000403", "carrier": "carrier-a", "source-code": "99"},
        ])

    def test_only_requested_warehouse_rows_appear(self):
        self.assertEqual(transform("NB-01").xpath("//accepted/@tracking"), ["000404"])
        self.assertEqual(len(transform("NONE")), 0)

    def test_ambiguous_mapping_stops_transform(self):
        mappings = xml("mappings.xml")
        etree.SubElement(mappings, "state", carrier="carrier-a", event="10", status="INVALID")
        with self.assertRaisesRegex(etree.XSLTApplyError, "duplicate carrier mapping"):
            transform("HZ-01", mappings)


if __name__ == "__main__":
    print(f"lxml {etree.LXML_VERSION}; libxslt {etree.LIBXSLT_VERSION}", flush=True)
    unittest.main(verbosity=2)
