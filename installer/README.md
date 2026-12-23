# Windows installer

On Windows x64, run `python installer/build.py` from a checkout with Git, Python 3.12 and the .NET Framework 4.8 compiler available. The installer and checksum are written to `dist`. The executable embeds the tracked engine files, an explicit list of Studio assets and the runtime lock file. Local histories, credentials, videos and developer environments are excluded.

The installer uses [uv](https://github.com/astral-sh/uv) to provision a private CPython 3.12 runtime and install binary wheels from [PyPI](https://pypi.org). It checks pinned SHA-256 values for uv, [FFmpeg](https://github.com/GyanD/codexffmpeg) and [Node.js](https://nodejs.org/). Python packages are installed from runtime.txt with --require-hashes and --no-deps. To update the lock file, review runtime.in and run the following from the project root on Windows x64.

```powershell
uv pip compile installer/runtime.in --python-version 3.12 --only-binary :all: --excludes installer/exclude.txt --generate-hashes --no-header --no-annotate -o installer/runtime.txt
```

Use a new, empty test directory as the working directory. Run the compiled executable with `/test` to install into a Test Installation subfolder, record setup-test.log and create a local test shortcut. This tests provisioning and import checks without registering an uninstall entry or opening a browser. For a release, also run an analysis from that installation, scan the setup file and verify the published checksum.

Studio serves its interface on 127.0.0.1. It is designed for a trusted single-user workstation. Avoid sensitive media on shared computers. Use media you trust and have permission to process. Analysis runs locally by default. Media downloads, model downloads and optional cloud AI use network services. This package does not include a code-signing certificate or an automatic updater.
