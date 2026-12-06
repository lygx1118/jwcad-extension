from jww_to_dwg.bootstrap import ensure_runtime_dependencies

if not ensure_runtime_dependencies():
    raise SystemExit(1)

from jww_to_dwg.ui_app import main


if __name__ == "__main__":
    main()
