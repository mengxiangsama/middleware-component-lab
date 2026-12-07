from pathlib import Path
import tempfile
from xml.etree import ElementTree as ET

NS = "{urn:lab:warehouse:shipment:v1}"
ROOT = NS + "manifest"
RECORD = NS + "shipment"
UNITS = NS + "units"


def summarize(file, detach):
    root = None
    depth = rows = items = 0
    first = last = None
    with file.open("rb") as src:
        for phase, item in ET.iterparse(src, events=("start", "end")):
            if phase == "start":
                depth += 1
                if depth == 1:
                    if item.tag != ROOT:
                        raise ValueError("wrong root")
                    root = item
                continue
            if depth == 2:
                if item.tag != RECORD or len(item) != 1 or item[0].tag != UNITS or len(item[0]):
                    raise ValueError("bad record shape")
                tracking = item.attrib.get("tracking")
                units = item[0].text
                if not (tracking and units and units.isascii() and units.isdecimal() and int(units) > 0):
                    raise ValueError("bad business fields")
                rows += 1
                items += int(units)
                if first is None:
                    first = tracking
                last = tracking
                item.clear()
                if detach:
                    root.remove(item)
            depth -= 1
    return (rows, items, first, last), len(root)


def main():
    with tempfile.TemporaryDirectory(prefix="elementtree-shipment-") as directory:
        batch = Path(directory) / "shipments.xml"
        with batch.open("w", encoding="utf-8") as out:
            out.write('<manifest xmlns="urn:lab:warehouse:shipment:v1">')
            for index in range(1, 5001):
                out.write(f'<shipment tracking="{index:06d}"><units>{1 + index % 3}</units></shipment>')
            out.write("</manifest>")
        baseline, left = summarize(batch, False)
        complete, detached = summarize(batch, True)
        assert baseline == complete == (5000, 10001, "000001", "005000")
        assert left == 5000 and detached == 0
        print("clear only retained", left, "child elements; detach retained", detached)
        print("rows, units, first and last:", complete)
        cut = Path(directory) / "cut.xml"
        cut.write_text(batch.read_text().removesuffix("</manifest>"), encoding="utf-8")
        published = (42, 77, "000011", "000052")
        try:
            published, _ = summarize(cut, True)
        except ET.ParseError:
            pass
        else:
            raise AssertionError("truncated XML accepted")
        assert published == (42, 77, "000011", "000052")
        print("truncated closing tag rejected; previous summary unchanged")


if __name__ == "__main__":
    main()
