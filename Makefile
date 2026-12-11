# Game of Life - sparse chunk simulator
# Build: make (mingw32-make on Windows) ; test: make test ; clean: make clean

CC      := gcc
CFLAGS  := -std=c11 -Wall -Wextra -O2 -Iinclude
LDFLAGS :=

# Directory layout
SRC_DIR   := src
INC_DIR   := include
TEST_DIR  := tests
BIN_DIR   := bin

# Platform detection: GNU make defines OS=Windows_NT on Windows.
ifeq ($(OS),Windows_NT)
EXE         := .exe
SHARED_EXT  := .dll
SHARED_LINK := -shared -Wl,--export-all-symbols
PIC         :=
LDLIBS      :=
PYTHON      ?= python
MKDIR       := mkdir $(subst /,\,$(BIN_DIR))
else
EXE         :=
UNAME_S     := $(shell uname -s)
PYTHON      ?= python3
ifeq ($(UNAME_S),Darwin)
SHARED_EXT  := .dylib
SHARED_LINK := -dynamiclib
LDLIBS      :=
else
SHARED_EXT  := .so
SHARED_LINK := -shared
LDLIBS      := -ldl
endif
PIC         := -fPIC
MKDIR       := mkdir -p $(BIN_DIR)
endif

# Library sources: everything in src/ except main.c (the CLI entry point)
LIB_SRCS  := $(filter-out $(SRC_DIR)/main.c,$(wildcard $(SRC_DIR)/*.c))
LIB_OBJS  := $(patsubst $(SRC_DIR)/%.c,$(BIN_DIR)/%.o,$(LIB_SRCS))

TARGET    := $(BIN_DIR)/life$(EXE)

# Shared library exposing the C engine to the Python GUI (ctypes)
LIB_SHARED := $(BIN_DIR)/liblife$(SHARED_EXT)

# Test executables: one per test source (file test_foo.c -> bin/test_foo).
# rule_highlife.c is a shared library, not a test executable: exclude it.
TEST_SRCS := $(filter-out $(TEST_DIR)/rule_highlife.c,$(wildcard $(TEST_DIR)/*.c))
TEST_BINS := $(patsubst $(TEST_DIR)/%.c,$(BIN_DIR)/%$(EXE),$(TEST_SRCS))

# Run the binaries through Python: the recipe is identical whether make uses
# cmd.exe (local MinGW) or sh.exe (GitHub Actions Windows with Git for Windows).
RUN_TESTS := $(PYTHON) tests/run_tests.py $(TEST_BINS)

# Test rule library loaded dynamically by test_rule (HighLife B36/S23)
RULE_SHARED := $(BIN_DIR)/rule_highlife$(SHARED_EXT)

BENCH     := $(BIN_DIR)/bench$(EXE)

.PHONY: all test test_san py_test clean bench bundle

all: $(TARGET) $(LIB_SHARED)

# Link step: assemble the executable from object files
$(TARGET): $(LIB_OBJS) $(BIN_DIR)/main.o | $(BIN_DIR)
	$(CC) $(CFLAGS) $^ -o $@ $(LDLIBS) $(LDFLAGS)

# Shared library for the Python GUI (ctypes). MinGW exports all global
# symbols by default when no .def file is given; POSIX needs position
# independent code, so it is built straight from the sources with -fPIC.
ifeq ($(OS),Windows_NT)
$(LIB_SHARED): $(LIB_OBJS) | $(BIN_DIR)
	$(CC) $(CFLAGS) -shared $^ -o $@ -Wl,--export-all-symbols
else
$(LIB_SHARED): $(LIB_SRCS) $(wildcard $(INC_DIR)/*.h) | $(BIN_DIR)
	$(CC) $(CFLAGS) $(PIC) $(SHARED_LINK) $(LIB_SRCS) -o $@ $(LDFLAGS) $(LDLIBS)
endif

# Separate compilation: one object per source module
$(BIN_DIR)/%.o: $(SRC_DIR)/%.c | $(BIN_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

# Test executables link the library objects
$(BIN_DIR)/%$(EXE): $(TEST_DIR)/%.c $(LIB_OBJS) | $(BIN_DIR)
	$(CC) $(CFLAGS) $< $(LIB_OBJS) -o $@ $(LDLIBS) $(LDFLAGS)

# Test rule library: compiled as a shared object/dynamic library
$(RULE_SHARED): $(TEST_DIR)/rule_highlife.c | $(BIN_DIR)
	$(CC) $(CFLAGS) $(PIC) $(SHARED_LINK) $< -o $@ $(LDFLAGS)

# Benchmark harness (built on demand: make bench)
$(BENCH): bench/bench.c $(LIB_OBJS) | $(BIN_DIR)
	$(CC) $(CFLAGS) $< $(LIB_OBJS) -o $@ $(LDLIBS) $(LDFLAGS)

bench: $(BENCH)

# Run every test executable (the loop is platform-specific)
test: $(TEST_BINS) $(RULE_SHARED) $(TARGET) $(LIB_SHARED)
	$(RUN_TESTS)

# Sanitizer build (ASan + UBSan) in a separate bin/san tree, so the normal
# artefacts are left untouched. Linux/macOS toolchains and CI support it;
# WinLibs MinGW does not ship libasan.
SAN_CFLAGS  := -std=c11 -Wall -Wextra -O1 -g -fsanitize=address,undefined \
               -fno-omit-frame-pointer -Iinclude
SAN_LDFLAGS := -fsanitize=address,undefined

ifeq ($(OS),Windows_NT)
test_san:
	@echo "test_san: ASan/UBSan are not available in this MinGW toolchain."
	@echo "Run 'make test_san' on Linux/macOS or let the CI sanitizer job do it."
	@exit 1
else
test_san:
	$(MAKE) test BIN_DIR=$(BIN_DIR)/san CFLAGS="$(SAN_CFLAGS)" \
	        LDFLAGS="$(SAN_LDFLAGS)"
endif

# Headless Python tests (RLE, GIF recorder, GUI helpers). Override the
# interpreter with: make py_test PYTHON=python3
PYTHON ?= python

py_test:
	$(PYTHON) -m unittest discover -s tests/python -v

# Optional PyInstaller one-folder bundle (install it first:
#   python -m pip install pyinstaller). Output: dist/GameOfLife/.
PYINSTALLER ?= pyinstaller

bundle: $(LIB_SHARED)
	$(PYINSTALLER) --noconfirm --clean packaging/life_gui.spec

$(BIN_DIR):
	$(MKDIR)

ifeq ($(OS),Windows_NT)
clean:
	-del /q $(BIN_DIR)\*.o 2>nul
	-del /q $(BIN_DIR)\*.exe 2>nul
	-del /q $(BIN_DIR)\*.dll 2>nul
	-del /q $(BIN_DIR)\*.so 2>nul
	-del /q $(BIN_DIR)\*.dylib 2>nul
else
clean:
	rm -rf $(BIN_DIR)
endif
