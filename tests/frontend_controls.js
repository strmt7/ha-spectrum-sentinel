/* Look up rendered controls in the packaged Home Assistant UI. Executed by
 * WebDriver in one page at a time. Never read credentials or change form data. */
function frontendControl(step, action) {
  function* elements(root, selector) {
    if (root.shadowRoot) yield* elements(root.shadowRoot, selector);
    for (const element of root.querySelectorAll("*")) {
      if (element.matches(selector)) yield element;
      if (element.shadowRoot) yield* elements(element.shadowRoot, selector);
    }
  }

  function find(selector, predicate = () => true, root = document) {
    if (!root) return null;
    for (const element of elements(root, selector)) {
      if (predicate(element)) return element;
    }
    return null;
  }

  function visible(element) {
    return element?.checkVisibility({ visibilityProperty: true, opacityProperty: true });
  }
  const inside = (parent, selector) => parent ? find(selector, visible, parent) : null;
  const field = (tag, name) => find(tag, el => el.schema?.name === name);
  const section = name => inside(field("ha-form-expandable", name), "#summary");
  const checkbox = name => inside(field("ha-form-boolean", name), "ha-checkbox");
  const panel = () => find("spectrum-observatory-panel")?.shadowRoot;
  const primary = text => find('ha-button[slot="primaryAction"]', el =>
    visible(el) && !el.loading && el.textContent.trim() === text);
  const settings = () => panel()?.getElementById("settings-link");

  if (action === "diagnose") {
    // Keep diagnostic output restricted to element types, never field contents.
    const stages = ["ha-authorize", "ha-auth-flow", "home-assistant", "ha-sidebar",
      "ha-panel-custom", "spectrum-observatory-panel", "ha-config-integration-page",
      "ha-config-entry-row", "step-flow-form", "ha-form-expandable", "ha-entity-picker",
      "ha-selector-text", "step-flow-create-entry", "ha-alert"];
    return [...new Set([...elements(document, stages.join(","))].map(node => node.localName))];
  }

  function target() {
    switch (step) {
      case "username":
      case "password":
        return find('input[name="' + step + '"]', visible);
      case "login":
        return inside(find("ha-auth-flow"), ".action ha-button");
      case "loopback": {
        // The empty test home has no previous HTTP settings. Only accept
        // its single, expected change to the isolated IPv4 loopback address.
        const dialog = find("dialog-http-pending-config")?.shadowRoot;
        const changes = dialog?.querySelectorAll("li");
        if (changes?.length !== 1) return null;
        const label = selector => changes[0].querySelector(selector)?.textContent.trim();
        if (label(".field") !== "Listen addresses" || label(".old") !== "Not set" ||
            label(".new") !== "127.0.0.1") return null;
        const button = inside(dialog, 'ha-button[slot="primaryAction"]');
        return button?.textContent.trim() === "Confirm" ? button : null;
      }
      case "overview":
      case "reset": {
        const root = panel();
        if (!root || !visible(settings()) || !visible(root.getElementById("page-overview"))) return null;
        const sensor = root.querySelector("#sensor-readings meter");
        const status = root.getElementById("signal-status");
        const ready = step === "reset" ?
          !sensor && !root.getElementById("workspace-body").hidden &&
            status.textContent !== "Sustained power rise" && root.textContent.includes("legacy-option") :
          visible(sensor) && sensor.value === -64;
        if (!ready) return null;
        const panelBox = root.host.getBoundingClientRect();
        if (panelBox.left < -1 || panelBox.right > innerWidth + 1 ||
            document.documentElement.scrollWidth > innerWidth + 1 ||
            root.textContent.includes("hidden-fixture-label") || root.textContent.includes("private_fixture")) {
          throw Error("The native panel overflows or exposes the sensor name");
        }
        return settings();
      }
      case "menu":
        return inside(panel()?.getElementById("menu"), "ha-icon-button");
      case "sidebar":
        return find("#sidebar-panel-spectrum-observatory", visible);
      case "settings":
        return settings();
      case "configure": {
        const page = find("ha-config-integration-page");
        if (!page) return null;
        const entry = find("ha-config-entry-row",
          row => row.data?.entry?.domain === "spectrum_observatory", page);
        if (!entry?.manifest) return null;
        if (!entry.manifest.single_config_entry || find("ha-button",
          el => visible(el) && el.textContent.trim() === "Add hub", page)) {
          throw Error("Home Assistant still offers to add another hub");
        }
        const button = inside(entry, 'ha-icon-button[slot="end"]');
        return button?.label === "Configure" ? button : null;
      }
      case "warning":
        return find("p", el => visible(el) && el.textContent.includes("Save any events") &&
          el.textContent.includes("history") && el.textContent.includes("baseline"));
      case "signals":
        return section("signal_selection");
      case "sensor":
        return find("ha-entity-picker", el => visible(el) && el.value === "sensor.private_fixture");
      case "receivers":
        return section("external_receivers");
      case "watch": {
        const receiver = checkbox("collector_enabled");
        const input = inside(field("ha-selector", "expected_receivers"), "input");
        if (!receiver?.checked || !visible(receiver) || input?.value !== "legacy-option" ||
            checkbox("clear_receiver_watch")?.checked !== false) return null;
        return input;
      }
      case "enabled":
      case "disabled": {
        const control = checkbox("use_ha_signal_strength");
        if (control?.checked !== (step === "enabled") || checkbox("use_bluetooth")?.checked !== false ||
            checkbox("use_local_wifi")?.checked !== false) return null;
        return inside(control, '[part~="control"]');
      }
      case "submit":
        return primary("Submit");
      case "finish":
        return primary("Finish");
      default:
        throw Error("Unknown frontend step");
    }
  }

  const control = target();
  if (!visible(control) || control.disabled) return null;
  if (action === "input") return control;
  if (action === "ready") return true;
  control.scrollIntoView({ block: "center", behavior: "instant" });
  const box = control.getBoundingClientRect();
  const x = Math.floor(box.left + box.width / 2);
  const y = Math.floor(box.top + box.height / 2);
  if (box.width < 1 || box.height < 1 || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return null;
  let hit = document.elementFromPoint(x, y);
  while (hit) {
    const next = hit.shadowRoot?.elementFromPoint(x, y);
    if (!next || next === hit) break;
    hit = next;
  }
  while (hit) {
    if (control === hit) return [x, y];
    hit = hit.assignedSlot || hit.parentElement || hit.getRootNode().host;
  }
  return null;
}
