# Game of Life - sparse chunk simulator
# Build: mingw32-make (or make) ; clean: mingw32-make clean

CC      := gcc
CFLAGS  ?= -std=c11 -Wall -Wextra -O2 -Iinclude
LDFLAGS ?=

# Directory layout
SRC_DIR := src
INC_DIR := include
BIN_DIR := bin

# Sources and objects (separate compilation)
SRCS    := $(wildcard $(SRC_DIR)/*.c)
OBJS    := $(patsubst $(SRC_DIR)/%.c,$(BIN_DIR)/%.o,$(SRCS))

TARGET  := $(BIN_DIR)/life.exe

.PHONY: all clean

all: $(TARGET)

# Link step: assemble the executable from object files
$(TARGET): $(OBJS) | $(BIN_DIR)
	$(CC) $(CFLAGS) $(OBJS) -o $@ $(LDFLAGS)

# Separate compilation: one object per source module
$(BIN_DIR)/%.o: $(SRC_DIR)/%.c | $(BIN_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

$(BIN_DIR):
	mkdir $(BIN_DIR)

clean:
	-del /q $(BIN_DIR)\*.o 2>nul
	-del /q $(BIN_DIR)\*.exe 2>nul
	-del /q $(BIN_DIR)\*.dll 2>nul
