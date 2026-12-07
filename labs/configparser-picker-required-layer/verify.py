#!/usr/bin/env python3
from configparser import ConfigParser, Error, ParsingError
from pathlib import Path
from tempfile import TemporaryDirectory

def parse(required_paths):
    # Parse the layers separately: a required site key must not inherit the default.
    validated = []
    for path in required_paths:
        layer = ConfigParser(interpolation=None)
        with path.open(encoding="utf-8") as source:
            layer.read_file(source, source=str(path))
        if layer.defaults():
            raise ValueError("[DEFAULT] is not accepted in these files")
        limit = layer.getint("picker", "max_units")
        if not 1 <= limit <= 100:
            raise ValueError("max_units must be between 1 and 100")
        validated.append(limit)
    return validated[-1]

with TemporaryDirectory(prefix="configparser-warehouse-") as directory:
    draft = Path(directory)
    base = draft / "default.ini"
    site = draft / "east.ini"
    base.write_text("[picker]\nmax_units=80\n", encoding="utf-8")
    site.write_text("[picker]\nmax_units=12\n", encoding="utf-8")
    active = parse((base, site))
    assert active == 12

    site.unlink()
    naive = ConfigParser(interpolation=None)
    loaded = naive.read([base, site], encoding="utf-8")
    assert loaded == [str(base)] and naive.getint("picker", "max_units") == 80
    site.write_text("[picker]\nnotes=mounted\n", encoding="utf-8")
    assert naive.read([base, site], encoding="utf-8") == [str(base), str(site)]
    assert naive.getint("picker", "max_units") == 80
    site.unlink()
    rejected = []
    for contents, wanted in [(None, "FileNotFoundError"),
                              ("[picker]\nmax_units=40\nnot an option\n", "ParsingError"),
                              ("[picker]\nmax_units=0\n", "ValueError"),
                              ("[picker]\nnotes=mounted\n", "NoOptionError"),
                              ("[DEFAULT]\nmax_units=80\n[picker]\n", "ValueError")]:
        if contents is not None:
            site.write_text(contents, encoding="utf-8")
        try:
            active = parse((base, site))
        except (OSError, Error, ValueError) as error:
            rejected.append(type(error).__name__)
        else:
            raise AssertionError("expected an invalid revision")
        assert active == 12 and rejected[-1] == wanted

    # A parser is not a transaction: even a reported parse failure may leave its state edited.
    site.write_text("[picker]\nmax_units=40\nnot an option\n", encoding="utf-8")
    try:
        naive.read([base, site], encoding="utf-8")
    except ParsingError:
        assert naive.getint("picker", "max_units") == 40
    else:
        raise AssertionError("expected ParsingError")

    site.write_text("[picker]\nmax_units=18\n", encoding="utf-8")
    active = parse((base, site))
    assert active == 18

print(f"required east override: live=12; naive missing_file_or_key=80; naive malformed=40; "
      f"rejected={','.join(rejected)} live_still=12; fixed_live={active}; "
      f"temp_removed={not draft.exists()}")
