/*
 * This program is free software: you can redistribute it and/or modify it under
 * the terms of the GNU General Public License as published by the Free Software
 * Foundation, either version 3 of the License, or (at your option) any later
 * version.
 *
 * This program is distributed in the hope that it will be useful, but WITHOUT
 * ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
 * FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
 * details.
 *
 * You should have received a copy of the GNU General Public License along with
 * this program. If not, see <https://www.gnu.org/licenses/>.
 */

#include "hid.h"

#include "commands.h"
#include "hardware/hardware.h"
#include "keycodes.h"
#include "matrix.h"
#include "tusb.h"
#include "usb_descriptors.h"

// Track how many keys are currently in the 6KRO part of the report
static uint8_t num_6kro_keys;
static hid_nkro_kb_report_t kb_report;

static bool aux_changed;
static uint16_t system_report;
static uint16_t consumer_report;
static hid_mouse_report_t mouse_report;

#if !defined(HID_DISABLED)
enum { KEYBOARD_QUEUE_SIZE = 16 };
static hid_nkro_kb_report_t keyboard_queue[KEYBOARD_QUEUE_SIZE];
static hid_nkro_kb_report_t last_queued;
static uint8_t queue_head, queue_count;
static bool keyboard_in_flight, keyboard_online;
static uint32_t queue_overflows;

static void queue_keyboard(bool force) {
  if (!keyboard_online || (!force && memcmp(&kb_report, &last_queued, sizeof(kb_report)) == 0))
    return;
  last_queued = kb_report;
  uint8_t index;
  if (queue_count == KEYBOARD_QUEUE_SIZE) {
    // Keep the in-flight head and the newest state so a release cannot stick.
    index = (uint8_t)(((unsigned)queue_head + queue_count - 1U) % KEYBOARD_QUEUE_SIZE);
    queue_overflows++;
  } else {
    index = (uint8_t)((queue_head + queue_count) % KEYBOARD_QUEUE_SIZE);
    queue_count++;
  }
  keyboard_queue[index] = kb_report;
}

void tud_mount_cb(void) {
#ifdef HE60_FRAME_SCAN
  analog_usb_mounted();
#endif
  queue_head = queue_count = 0;
  keyboard_in_flight = false;
  keyboard_online = true;
  queue_keyboard(true);
}

void tud_umount_cb(void) {
#ifdef HE60_FRAME_SCAN
  analog_set_sync(false);
#endif
  keyboard_online = keyboard_in_flight = false;
  queue_head = queue_count = 0;
}

void tud_hid_set_protocol_cb(uint8_t instance, uint8_t protocol) {
  if (instance == USB_ITF_KEYBOARD)
    queue_keyboard(true);
}

void tud_hid_report_failed_cb(uint8_t instance, hid_report_type_t type,
                              const uint8_t *report, uint16_t len) {
  if (instance == USB_ITF_KEYBOARD && type == HID_REPORT_TYPE_INPUT)
    keyboard_in_flight = false;
}
#endif

/**
 * @brief Find the next available report and send it
 *
 * @param starting_report_id The report ID to start searching from
 *
 * @return None
 */
static void hid_send_hid_report(uint8_t starting_report_id) {
  static uint16_t prev_system_report = 0;
  static uint16_t prev_consumer_report = 0;
  static hid_mouse_report_t prev_mouse_report = {0};

  for (uint8_t report_id = starting_report_id; report_id < REPORT_ID_COUNT;
       report_id++) {
    switch (report_id) {
    case REPORT_ID_SYSTEM_CONTROL:
      if (system_report == prev_system_report)
        // Don't send the report if it hasn't changed
        break;
      prev_system_report = system_report;
      tud_hid_n_report(USB_ITF_HID, report_id, &system_report,
                       sizeof(system_report));
      return;

    case REPORT_ID_CONSUMER_CONTROL:
      if (consumer_report == prev_consumer_report)
        // Don't send the report if it hasn't changed
        break;
      prev_consumer_report = consumer_report;
      tud_hid_n_report(USB_ITF_HID, report_id, &consumer_report,
                       sizeof(consumer_report));
      return;

    case REPORT_ID_MOUSE:
      if (memcmp(&prev_mouse_report, &mouse_report,
                 sizeof(prev_mouse_report)) == 0)
        // Don't send the report if it hasn't changed
        break;
      prev_mouse_report = mouse_report;
      tud_hid_n_report(USB_ITF_HID, report_id, &mouse_report,
                       sizeof(mouse_report));
      return;

    default:
      break;
    }
  }
}

void hid_init(void) {}

void hid_keycode_add(uint8_t keycode) {
  const uint16_t hid_code = keycode_to_hid[keycode];

  if (!hid_code)
    // No HID code for this keycode
    return;

  bool found = false;
  switch (keycode) {
  case KEYBOARD_KEYCODE_RANGE:
    for (uint32_t i = 0; i < num_6kro_keys; i++) {
      if (kb_report.keycodes[i] == hid_code) {
        found = true;
        break;
      }
    }

    if (!found) {
      if (num_6kro_keys == 6) {
        // If the 6KRO report is full, remove the oldest key
        for (uint32_t i = 0; i < 5; i++)
          kb_report.keycodes[i] = kb_report.keycodes[i + 1];
        num_6kro_keys--;
      }
      kb_report.keycodes[num_6kro_keys++] = hid_code;
    }
    kb_report.bitmap[hid_code / 8] |= 1 << (hid_code & 7);
    break;

  case MODIFIER_KEYCODE_RANGE:
    kb_report.modifiers |= hid_code;
    break;

  case SYSTEM_KEYCODE_RANGE:
    aux_changed = true;
    system_report = hid_code;
    break;

  case CONSUMER_KEYCODE_RANGE:
    aux_changed = true;
    consumer_report = hid_code;
    break;

  case MOUSE_KEYCODE_RANGE:
    aux_changed = true;
    mouse_report.buttons |= hid_code;
    break;

  default:
    break;
  }
}

void hid_keycode_remove(uint8_t keycode) {
  const uint16_t hid_code = keycode_to_hid[keycode];

  if (!hid_code)
    // No HID code for this keycode
    return;

  switch (keycode) {
  case KEYBOARD_KEYCODE_RANGE:
    for (uint32_t i = 0; i < num_6kro_keys; i++) {
      if (kb_report.keycodes[i] == hid_code) {
        memmove(kb_report.keycodes + i, kb_report.keycodes + i + 1,
                sizeof(uint8_t) * (num_6kro_keys - i - 1));
        num_6kro_keys--;
        kb_report.keycodes[num_6kro_keys] = 0;
        break;
      }
    }
    kb_report.bitmap[hid_code / 8] &= ~(1 << (hid_code & 7));
    // Six visible slots may have evicted a seventh, still-held key.
    if (num_6kro_keys == 5) {
      for (uint8_t code = 1; code < NUM_NKRO_BYTES * 8; code++) {
        if ((kb_report.bitmap[code / 8] & (1U << (code & 7))) &&
            !memchr(kb_report.keycodes, code, num_6kro_keys)) {
          kb_report.keycodes[num_6kro_keys++] = code;
          break;
        }
      }
    }
    break;

  case MODIFIER_KEYCODE_RANGE:
    kb_report.modifiers &= ~hid_code;
    break;

  case SYSTEM_KEYCODE_RANGE:
    aux_changed = true;
    if (system_report == hid_code)
      // Only remove the system report if it matches the one we're trying to
      system_report = 0;
    break;

  case CONSUMER_KEYCODE_RANGE:
    aux_changed = true;
    if (consumer_report == hid_code)
      // Only remove the consumer report if it matches the one we're trying to
      consumer_report = 0;
    break;

  case MOUSE_KEYCODE_RANGE:
    aux_changed = true;
    mouse_report.buttons &= ~hid_code;
    break;

  default:
    break;
  }
}

void hid_task(void) {
#if !defined(HID_DISABLED)
  if (!queue_count || keyboard_in_flight || !tud_hid_n_ready(USB_ITF_KEYBOARD))
    return;
  const uint16_t len = tud_hid_n_get_protocol(USB_ITF_KEYBOARD) == HID_PROTOCOL_BOOT
                           ? 8 : sizeof(kb_report);
  keyboard_in_flight = tud_hid_n_report(USB_ITF_KEYBOARD, 0, &keyboard_queue[queue_head], len);
#endif
}

uint32_t hid_keyboard_overflows(void) {
#if !defined(HID_DISABLED)
  return queue_overflows;
#else
  return 0;
#endif
}

void hid_send_reports(void) {
#if !defined(HID_DISABLED)
  if (tud_suspended())
    tud_remote_wakeup();
  queue_keyboard(false);
  hid_task();
  // Other HID report IDs retain their existing completion chain.
  if (aux_changed && keyboard_online) {
    aux_changed = false;
    while (keyboard_online && !tud_hid_n_ready(USB_ITF_HID))
      tud_task();
    if (keyboard_online)
      hid_send_hid_report(REPORT_ID_SYSTEM_CONTROL);
  }
#endif
}

//--------------------------------------------------------------------+
// TinyUSB Callbacks
//--------------------------------------------------------------------+

uint16_t tud_hid_get_report_cb(uint8_t instance, uint8_t report_id,
                               hid_report_type_t report_type, uint8_t *buffer,
                               uint16_t reqlen) {
  return 0;
}

void tud_hid_set_report_cb(uint8_t instance, uint8_t report_id,
                           hid_report_type_t report_type, const uint8_t *buffer,
                           uint16_t bufsize) {
  if (instance == USB_ITF_RAW_HID && report_id == 0 &&
      report_type == HID_REPORT_TYPE_OUTPUT)
    command_enqueue(buffer, bufsize);
}

void tud_hid_report_complete_cb(uint8_t instance, const uint8_t *report,
                                uint16_t len) {
#if !defined(HID_DISABLED)
  if (instance == USB_ITF_KEYBOARD && keyboard_in_flight && queue_count) {
    queue_head = (uint8_t)((queue_head + 1U) % KEYBOARD_QUEUE_SIZE);
    queue_count--;
    keyboard_in_flight = false;
  }
#endif
  if (instance == USB_ITF_HID)
    // Start from the next report ID
    hid_send_hid_report(report[0] + 1);
}
