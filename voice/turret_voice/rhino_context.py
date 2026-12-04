"""Write Picovoice Rhino context files (rhino/turret_en.yml, turret_fr.yml)
from commands.yaml, to import at console.picovoice.ai and train into .rhn files."""

import yaml

from .commands import LANGS, CommandTable
from .paths import RHINO


def main() -> None:
    table = CommandTable.load()
    RHINO.mkdir(exist_ok=True)
    for lang in LANGS:
        sub = table.subset(lang)
        expressions = {c: [p.text for p in sub.phrases if p.command == c] for c in sub.commands}
        path = RHINO / f"turret_{lang}.yml"
        path.write_text(yaml.safe_dump({"context": {"expressions": expressions}},
                                       allow_unicode=True, sort_keys=True))
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
