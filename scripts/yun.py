"""Drive-only entry point compatible with the full Yun CLI."""
import sys
import yun_drive

if __name__ == "__main__":
    if sys.argv[1:2] != ["drive"]:
        sys.exit("Usage: python scripts/yun.py drive --help")
    sys.exit(yun_drive.main(sys.argv[2:]))
