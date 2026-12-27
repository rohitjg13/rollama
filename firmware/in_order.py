"""Links our libraries by name. Or else their order depends on the folder that this is built in, and
nobody could build exactly the file that comes with ropaca."""

Import("env")  # type: ignore[name-defined]  # noqa: F821 - PlatformIO runs this
libraries = env["LIBS"]  # type: ignore[name-defined]  # noqa: F821
built = [library for library in libraries if not isinstance(library, str)]
others = [library for library in libraries if isinstance(library, str)]  # the compiler's own
env.Replace(LIBS=sorted(built, key=str) + others)  # type: ignore[name-defined]  # noqa: F821
