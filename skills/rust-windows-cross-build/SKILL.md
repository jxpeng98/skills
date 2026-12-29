---
name: rust-windows-cross-build
description: "Build Rust for Windows x64 MSVC on Apple Silicon or test in Parallels. Skip shell or REPL discovery when commands are forbidden."
---

# Rust Windows Cross Build

Match each claim to its evidence.

- **Build.** Use the project's workflow or cargo-xwin with
  `x86_64-pc-windows-msvc`. Check host build tools versus target libraries.
  Verify AMD64 PE32+ headers for the executable and every in-process DLL.
  Compiled tests still need execution.
- **Runtime.** Match package hashes after transfer. Exercise the shipped
  package with its dependencies and record the environment and failures.
  Windows 11 Arm runs x64 under emulation.
- **Native x64.** Flag missing native evidence for CPU features, drivers,
  installers or performance. Keep CI changes within the request.

For execution see `references/workflow.md`. Global installs and Microsoft
SDK licence acceptance need authorization.
