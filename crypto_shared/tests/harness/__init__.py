r"""Stage 0.3 offline test harness package.

All modules here are test-only helpers. They import only the standard library
and never touch production code, the real PAPER databases, `.env` files, or
the network. Importing this package from a test must not perform any I/O
beyond reading files under D:\crypto_shared\tests\fixtures.
"""
