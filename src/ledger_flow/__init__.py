from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ledger-flow")
except PackageNotFoundError:
    __version__ = "0.0.0+unknown"
