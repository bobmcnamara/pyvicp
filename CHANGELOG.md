# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.2.1] - 2026-12-07

### Fixed
- `serial_poll()` timed out on instruments that ignore a serial poll sent as
  the first message on a connection (seen on a WaveRunner HRO 66Zi, firmware
  11.7.0). This affected a `Client` whose first call was `serial_poll()`, and
  the in-band fallback after a failed OOB probe, which resets the connection.
  An `*IDN?` query is now exchanged first if nothing has been received on the
  connection.

## [1.2.0] - 2026-12-07

### Added
- `Client(..., use_oob=True)` argument. When the instrument reports VICP v1a,
  `serial_poll()` tries the out-of-band (OOB) technique first. If no reply
  arrives within `OOB_TIMEOUT_SECS` (1.0 s), the connection is reset and the
  in-band technique is used for the rest of that `Client`'s life. Pass
  `use_oob=False` to always use the in-band technique.
- `Client` can be used as a context manager (`with Client(...) as c:`).
- `scripts/test_oob_serial_poll.py`, a hardware test for OOB serial poll
  behaviour (latency, pending-response handling, where the OOB reply goes, and
  an in-band baseline).

### Changed
- **Behaviour:** the `timeout` argument to `Client` is now the I/O timeout as
  well as the connect timeout. Previously it only applied to the connect and
  was then overwritten with the 10 s default. `timeout=None` uses the default,
  and `timeout=0` is no longer replaced by the default.
- **Behaviour:** `serial_poll()` waits for the OOB reply with `select()` on the
  exceptional-condition set and reads the urgent byte non-blocking. Before, it
  blocked in `recv(MSG_OOB)` until the full socket timeout whenever no ordinary
  data was readable.
- The I/O timeout and keepalive setting are re-applied on every reconnect,
  instead of being lost when the connection was reset.
- `_receive_flush` discards data in 64 KB chunks instead of allocating the
  whole block, which could be up to 4 GB.
- The debug log in `_send_packet` only decodes the first 20 bytes of the
  payload, and only when debug logging is enabled.
- Type annotations corrected (`Optional[int]` for `buf_len`, `bytearray`
  return types, `bool` fields). `receive()` and `recv_block()` now always return
  `bytes`.
- `__version__` is read from the installed package metadata with
  `importlib.metadata`, falling back to `0.0.0+unknown` if the package is not
  installed. The version is still derived from git tags by setuptools-scm.
- `pyvicp.__all__` now declares the public API (`Client`, `ProtocolError`,
  `SERVER_PORT_NUM`, `EXR_LOOKUP` and `__version__`).
- Docstrings completed (`Args`, `Returns`, `Raises`) and added to the public
  methods; code-quality fixes for ruff, darglint and pylint.

### Fixed
- `device_clear()` slept for 100 seconds before reconnecting; it now waits
  `RECONNECT_DELAY_SECS` (0.1 s).
- A connection closed by the instrument made the receive loop spin forever. It
  now raises `ConnectionError`.
- A timeout in the middle of a read left the stream out of sync. The
  connection is now reset if some, but not all, of the bytes had arrived.
- SRQ state was never reported as asserted, because the packet byte was
  compared to the string `"1"`. An empty or out-of-state SRQ packet now raises
  `ProtocolError` instead of an `AssertionError`/`IndexError`.
- `close()` could leak the socket if `shutdown()` failed.
- `import pyvicp` raised `ValueError` for untagged or post-release versions,
  because the generated `version.py` assumed a version of the form `X.Y.Z`.

### Removed
- `pyvicp.version` (the setuptools-scm generated `version.py`) and its
  `version_info` tuple. Nothing in this repository, pyvisa or pyvisa-py used
  it. Use `pyvicp.__version__` instead.

### Notes
- The OOB serial poll was observed to work over a direct link to a WaveRunner
  HRO 66Zi (firmware 8.3.0 and 11.7.0) but not through a routed/VPN path,
  where the TCP urgent flag appears to be stripped. In that case the first
  `serial_poll()` takes about 1 s longer and any unread response is discarded,
  as with the in-band technique.

## [1.1.0]

Summarised from the commit history; not described in detail at release time.

### Added
- `py.typed` marker file.
- `Client.keepalive` property.

### Changed
- Receive state machine refactored into a `RecvBlock` class.
- `Client` `timeout` parameter is now a float in seconds.
- `bytearray.extend()` is used when sending, to avoid an extra data copy.
- Code reformatted with black.

[Unreleased]: https://github.com/bobmcnamara/pyvicp/compare/1.2.1...HEAD
[1.2.1]: https://github.com/bobmcnamara/pyvicp/compare/1.2.0...1.2.1
[1.2.0]: https://github.com/bobmcnamara/pyvicp/compare/1.1.0...1.2.0
[1.1.0]: https://github.com/bobmcnamara/pyvicp/releases/tag/1.1.0
