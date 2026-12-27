// Included inside libvirtualhid's Linux backend to reuse its key/button maps.
// Each device uses its own Wayland connection, scoped to the capture session.
class WaylandConnection {
protected:
  wl_display *display = nullptr;
  wl_seat *seat = nullptr;
  zwp_virtual_keyboard_manager_v1 *keyboards = nullptr;
  zwlr_virtual_pointer_manager_v1 *pointers = nullptr;

  static void global(void *data, wl_registry *registry, uint32_t id, const char *name, uint32_t) {
    auto &self = *static_cast<WaylandConnection *>(data);
    auto bind = [&](auto *&target, const wl_interface &interface) {
      if (!target && std::strcmp(name, interface.name) == 0) {
        using Proxy = std::remove_reference_t<decltype(target)>;
        target = static_cast<Proxy>(wl_registry_bind(registry, id, &interface, 1));
      }
    };
    bind(self.seat, wl_seat_interface);
    bind(self.keyboards, zwp_virtual_keyboard_manager_v1_interface);
    bind(self.pointers, zwlr_virtual_pointer_manager_v1_interface);
  }

  bool connect_session() {
    const char *name = std::getenv("WAYLAND_DISPLAY");
    if (!name || !*name || std::getenv("WAYLAND_SOCKET")) return false;
    display = wl_display_connect(name);
    if (!display) return false;
    static const wl_registry_listener listener {global, [](void *, wl_registry *, uint32_t) {}};
    auto *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &listener, this);
    const int result = wl_display_roundtrip(display);
    wl_registry_destroy(registry);
    return result >= 0 && seat;
  }

  static uint32_t timestamp() {
    using namespace std::chrono;
    return static_cast<uint32_t>(duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count());
  }

  OperationStatus flush() {
    if (wl_display_flush(display) < 0)
      return OperationStatus::failure(ErrorCode::backend_failure, "cannot flush Wayland input");
    return OperationStatus::success();
  }

  ~WaylandConnection() {
    if (pointers) zwlr_virtual_pointer_manager_v1_destroy(pointers);
    if (keyboards) zwp_virtual_keyboard_manager_v1_destroy(keyboards);
    if (seat) wl_seat_destroy(seat);
    if (display) wl_display_disconnect(display);
  }
};

class WaylandKeyboard final : public BackendKeyboard, private WaylandConnection {
  zwp_virtual_keyboard_v1 *keyboard = nullptr;
  xkb_state *state = nullptr;
  std::set<int> down;

public:
  bool init() {
    if (!connect_session() || !keyboards) return false;
    auto *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    if (!context) return false;
    auto *map = xkb_keymap_new_from_names(context, nullptr, XKB_KEYMAP_COMPILE_NO_FLAGS);
    xkb_context_unref(context);
    if (!map) return false;
    state = xkb_state_new(map);
    std::unique_ptr<char, decltype(&std::free)> text {
      xkb_keymap_get_as_string(map, XKB_KEYMAP_FORMAT_TEXT_V1), std::free};
    xkb_keymap_unref(map);
    if (!state || !text) return false;
    const size_t size = std::strlen(text.get()) + 1;
    const int fd = memfd_create("sunshine-keymap", MFD_CLOEXEC);
    if (fd < 0) return false;
    if (::write(fd, text.get(), size) != static_cast<ssize_t>(size)) {
      ::close(fd);
      return false;
    }
    keyboard = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(keyboards, seat);
    zwp_virtual_keyboard_v1_keymap(keyboard, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, size);
    ::close(fd);
    return wl_display_roundtrip(display) >= 0;
  }

  OperationStatus submit(const KeyboardEvent &event) override {
    if (!keyboard) return OperationStatus::failure(ErrorCode::device_closed, "keyboard closed");
    const int code = key_code_to_linux(event.key_code);
    if (code < 0) return OperationStatus::failure(ErrorCode::invalid_argument, "unknown key");
    if (event.pressed ? !down.insert(code).second : !down.erase(code))
      return OperationStatus::success();
    zwp_virtual_keyboard_v1_key(keyboard, timestamp(), code, event.pressed);
    // XKB keycodes start at 8, Wayland key events use evdev codes directly.
    if (xkb_state_update_key(state, code + 8, event.pressed ? XKB_KEY_DOWN : XKB_KEY_UP)) {
      zwp_virtual_keyboard_v1_modifiers(keyboard,
        xkb_state_serialize_mods(state, XKB_STATE_MODS_DEPRESSED),
        xkb_state_serialize_mods(state, XKB_STATE_MODS_LATCHED),
        xkb_state_serialize_mods(state, XKB_STATE_MODS_LOCKED),
        xkb_state_serialize_layout(state, XKB_STATE_LAYOUT_EFFECTIVE));
    }
    return flush();
  }

  OperationStatus type_text(const KeyboardTextEvent &event) override {
    return type_text_with_unicode_hex(event.text, [this](const KeyboardEvent &key) { return submit(key); });
  }

  OperationStatus close() override {
    if (keyboard) {
      for (int code : down) zwp_virtual_keyboard_v1_key(keyboard, timestamp(), code, 0);
      zwp_virtual_keyboard_v1_modifiers(keyboard, 0, 0, 0, 0);
      zwp_virtual_keyboard_v1_destroy(std::exchange(keyboard, nullptr));
      return flush();
    }
    return OperationStatus::success();
  }

  ~WaylandKeyboard() override {
    static_cast<void>(close());
    if (state) xkb_state_unref(state);
  }
};

class WaylandMouse final : public BackendMouse, private WaylandConnection {
  zwlr_virtual_pointer_v1 *pointer = nullptr;
  std::set<int> down;

public:
  bool init() {
    if (!connect_session() || !pointers) return false;
    pointer = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(pointers, seat);
    return wl_display_roundtrip(display) >= 0;
  }

  OperationStatus submit(const MouseEvent &event) override {
    if (!pointer) return OperationStatus::failure(ErrorCode::device_closed, "pointer closed");
    const auto time = timestamp();
    switch (event.kind) {
      using enum MouseEventKind;
      case relative_motion:
        zwlr_virtual_pointer_v1_motion(pointer, time, wl_fixed_from_int(event.x), wl_fixed_from_int(event.y));
        break;
      case absolute_motion:
        if (event.width <= 0 || event.height <= 0)
          return OperationStatus::failure(ErrorCode::invalid_argument, "invalid pointer extent");
        zwlr_virtual_pointer_v1_motion_absolute(pointer, time, std::clamp(event.x, 0, event.width),
          std::clamp(event.y, 0, event.height), event.width, event.height);
        break;
      case button: {
        const auto code = mouse_button_to_linux(event.button);
        if (event.pressed) down.insert(code);
        else down.erase(code);
        zwlr_virtual_pointer_v1_button(pointer, time, code, event.pressed);
        break;
      }
      case vertical_scroll:
      case horizontal_scroll: {
        const bool vertical = event.kind == vertical_scroll;
        const auto axis = vertical ? WL_POINTER_AXIS_VERTICAL_SCROLL : WL_POINTER_AXIS_HORIZONTAL_SCROLL;
        const double steps = event.high_resolution_scroll / (vertical ? -120.0 : 120.0);
        zwlr_virtual_pointer_v1_axis_source(pointer, WL_POINTER_AXIS_SOURCE_WHEEL);
        zwlr_virtual_pointer_v1_axis(pointer, time, axis, wl_fixed_from_double(steps * 15));
        break;
      }
    }
    zwlr_virtual_pointer_v1_frame(pointer);
    return flush();
  }

  OperationStatus close() override {
    if (pointer) {
      for (int code : down) zwlr_virtual_pointer_v1_button(pointer, timestamp(), code, 0);
      zwlr_virtual_pointer_v1_frame(pointer);
      zwlr_virtual_pointer_v1_destroy(std::exchange(pointer, nullptr));
      return flush();
    }
    return OperationStatus::success();
  }

  ~WaylandMouse() override { static_cast<void>(close()); }
};
