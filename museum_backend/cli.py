import argparse
import json
from .library import Library


def main():
    parser = argparse.ArgumentParser(description="Local museum photo library")
    parser.add_argument("--library", default="var/library", help="Managed library directory")
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import")
    importer.add_argument("directory")
    commands.add_parser("stats")
    listing = commands.add_parser("list")
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    library = Library(args.library)
    if args.command == "import":
        result = library.import_directory(args.directory)
    elif args.command == "stats":
        result = library.stats()
    else:
        result = library.list_photos(args.limit, args.offset)
    print(json.dumps(result, indent=2))
    if args.command == "import" and result["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
