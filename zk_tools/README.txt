zk_tools - scripts for Ziggy's Kitchen and the collision research (Python 3.10+, no Blender)

hold.py     Hold a changed add-on file for the next release:
              python hold.py <file> --task "<task>" --what "<one line>"
            Copies it to Claude outputs\unreleased\ziggys_kitchen\, records md5 and base in
            held.json, rewrites HELD.md. Never touches the add-on or the version.
release.py  Release everything held as one version:
              python release.py            (dry run, writes nothing)
              python release.py --apply    (backup, copy, bump, zip, clear staging, report)
            Stops before writing if a held file changed unrecorded or the add-on changed
            since a file was held. Moves released held files to Claude outputs\_to_delete\
            instead of deleting them. Reports go to releases\<version>.txt.
shiplib.py  Read / write corvette test ships (.json base exports and .nmsship), keeping each
            file's BOM, CRLF and indent; scale / length / set_scale / is_line / census.
zklib.py    Shared helpers.

Tests: ..\zk_tests\run_all.py
Note: HELD.md is now written by hold.py from held.json. Don't edit it by hand.
