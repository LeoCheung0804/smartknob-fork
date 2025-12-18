# SmartKnob AI Coding Instructions

## Project Overview
SmartKnob is an open-source input device with software-configurable endstops and virtual detents. The codebase consists of C++ firmware for ESP32 and TypeScript/Python software for host integration.

## Firmware (C++ / PlatformIO)
Located in `firmware/`.

### Architecture
- **Task-Based**: Uses FreeRTOS tasks for concurrency.
  - `MotorTask`: High-priority, handles BLDC motor control (SimpleFOC) and haptic feedback loop.
  - `DisplayTask`: Handles GC9A01 display updates.
  - `InterfaceTask`: Handles Serial communication (Protobuf) and logging.
- **Entry Point**: `src/main.cpp` initializes tasks and configuration.
- **Configuration**: `Configuration` class manages persistent settings.

### Build & Workflow
- **Build System**: PlatformIO (`platformio.ini`).
- **Commands**:
  - Build: `pio run`
  - Upload: `pio run -t upload`
  - Monitor: `pio device monitor`
- **Dependencies**: `Simple FOC`, `TFT_eSPI`, `FastLED`, `Nanopb`, `AceButton`, `PacketSerial`.

### Key Patterns
- **Inter-Task Communication**: Use thread-safe queues or direct method calls if synchronized. `InterfaceTask` often acts as the central hub for logging and config updates.
- **Haptics**: Implemented in `MotorTask`. The "feel" is defined by the current `SmartKnobConfig` (detents, endstops, snap points).
- **Hardware Abstraction**: Sensors (MT6701/TLV493D) and Motor drivers are abstracted but tightly coupled to the `MotorTask` loop.

## Software (TypeScript / Node.js)
Located in `software/js/`.

### Architecture
- **Monorepo**: Uses npm workspaces.
  - `packages/smartknobjs-proto`: Generated Protobuf bindings.
  - `packages/smartknobjs-core`: Core logic and state management.
  - `packages/smartknobjs-webserial`: Browser-based Web Serial integration.
  - `packages/smartknobjs-node`: Node.js serial integration.
- **Examples**: `example-webserial-timeline`, `example-cli`.

### Workflow
- **Setup**: `npm ci` in `software/js/`.
- **Build**: `npm run build` (builds all workspaces).
- **Run Example**: `npm run example-webserial-basic` (starts local dev server).

## Communication Protocol
Defined in `proto/smartknob.proto`.

- **Format**: Protocol Buffers (Nanopb on firmware).
- **Transport**: Serial (USB), COBS encoded packets.
- **Model**:
  - `ToSmartknob`: Host sends `SmartKnobConfig` (detents, position) or `RequestState`.
  - `FromSmartKnob`: Device sends `SmartKnobState` (position, velocity) or `Log`.
- **State vs Config**: The device reports `State`. The host sends `Config` to change behavior.

## Development Guidelines
1.  **Protobuf Changes**: If you modify `proto/smartknob.proto`, you must regenerate bindings for both firmware (`nanopb`) and software (`npm run build` in `smartknobjs-proto`).
2.  **Firmware Logging**: Use `interface_task.log()` instead of `Serial.print()` to ensure logs are encapsulated in Protobuf messages and don't corrupt the binary stream.
3.  **Motor Safety**: When modifying `MotorTask`, ensure the FOC loop remains non-blocking and high-frequency.
