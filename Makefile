# Game of Life - sparse chunk simulator
# Build: mingw32-make ; test: mingw32-make test ; clean: mingw32-make clean

CC      := gcc
CFLAGS  := -std=c11 -Wall -Wextra -O2 -Iinclude
LDFLAGS :=

# Directory layout
SRC_DIR   := src
INC_DIR   := include
TEST_DIR  := tests
BIN_DIR   := bin

# Library sources: everything in src/ except main.c (the CLI entry point)
LIB_SRCS  := $(filter-out $(SRC_DIR)/main.c,$(wildcard $(SRC_DIR)/*.c))
LIB_OBJS  := $(patsubst $(SRC_DIR)/%.c,$(BIN_DIR)/%.o,$(LIB_SRCS))

TARGET    := $(BIN_DIR)/life.exe

# Test executables: one per test source (file test_foo.c -> bin/test_foo.exe)
TEST_SRCS := $(wildcard $(TEST_DIR)/*.c)
TEST_BINS := $(patsubst $(TEST_DIR)/%.c,$(BIN_DIR)/%.exe,$(TEST_SRCS))

.PHONY: all test clean

all: $(TARGET)

# Link step: assemble the executable from object files
$(TARGET): $(LIB_OBJS) $(BIN_DIR)/main.o | $(BIN_DIR)
	$(CC) $(CFLAGS) $^ -o $@ $(LDFLAGS)

# Separate compilation: one object per source module
$(BIN_DIR)/%.o: $(SRC_DIR)/%.c | $(BIN_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

# Test executables link the library objects
$(BIN_DIR)/%.exe: $(TEST_DIR)/%.c $(LIB_OBJS) | $(BIN_DIR)
	$(CC) $(CFLAGS) $< $(LIB_OBJS) -o $@ $(LDFLAGS)

# Run every test executable (expanded by make into one cmd line)
test: $(TEST_BINS)
	$(foreach e,$(TEST_BINS),@echo RUN $(subst /,\,$(e)) && $(subst /,\,$(e)) || exit 1 & )@echo All tests passed.

$(BIN_DIR):
	mkdir $(BIN_DIR)

clean:
	-del /q $(BIN_DIR)\*.o 2>nul
	-del /q $(BIN_DIR)\*.exe 2>nul
	-del /q $(BIN_DIR)\*.dll 2>nul