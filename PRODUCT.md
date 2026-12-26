# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

A Home Assistant custom integration and a native sidebar panel. The panel
uses Home Assistant navigation and typography with a single dark color
scheme. It runs inside Home Assistant without a separate frontend server.

## Users

A homeowner monitoring the RF environment of their own property. The panel must
distinguish a change in the observed signal from a receiver that is unable to
see the signal.

## Product Purpose

Make observations from every safely accessible radio, and independently
measured RF power, visible in one place. Wi-Fi, Bluetooth, Zigbee, Thread,
and Z-Wave are first-class paths. Matter can supply diagnostics for its
underlying transport; Matter itself is not a radio. Report sustained changes
and evidence for automations without treating them as proof of intrusion.

## Capabilities and Constraints

- Build and test against a disposable Home Assistant instance. Do not change
  production to verify a feature.
- Capabilities depend on receivers, antennas, host visibility, and driver
  support. The software cannot turn Wi-Fi or Bluetooth observations into
  measured spectrum.
- Receive-only operation. Do not trigger Wi-Fi scans or change existing radios,
  channels, services, or network settings.
- Shared radios are observation-only. Use every documented, safely available
  cache, counter or pushed observation. Keep direct raw capture on a selected
  receive-only device with an explicit resource budget. An unavailable source
  is a coverage gap, not a reason to override shared hardware settings.
- A provider must say what it can read, when that data was last updated, and
  what it cannot measure. Add a relay or typed adapter when a new technology
  has no native path; do not rely on a device-model allowlist.
- Do not infer device coverage from missing data or attribute elevated RF power
  to an intruder.

## Product Principles

1. Show the source, time, and units for each measurement.
2. Keep protocol observations and measured RF power separate.
3. Indicate unmonitored, stale, and learning states rather than reporting an
   all-clear.
4. Show a diagnostic conclusion only with its supporting observations,
   missing coverage and validated uncertainty. Do not claim intent.
