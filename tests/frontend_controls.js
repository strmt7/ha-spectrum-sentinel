/* Look up rendered controls in the packaged Home Assistant UI. Executed by
 * WebDriver in one page at a time. Never read credentials or change form data. */
function frontendControl(step, action, width) {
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
  const menu = () => inside(panel()?.getElementById("menu"), "ha-icon-button");
  function layout() {
    const box = panel()?.host.getBoundingClientRect();
    return {
      viewport: innerWidth, page: document.documentElement.scrollWidth,
      left: box?.left, right: box?.right, menu: Boolean(menu()),
    };
  }

  if (action === "diagnose") {
    // Report component types and dimensions only, never field contents.
    const stages = ["ha-authorize", "ha-auth-flow", "home-assistant", "ha-sidebar",
      "ha-panel-custom", "spectrum-observatory-panel", "ha-config-dashboard", "ha-config-integration-page",
      "ha-config-entry-row", "step-flow-form", "ha-form-expandable", "ha-entity-picker",
      "ha-selector-text", "step-flow-create-entry", "ha-alert"];
    const components = [...new Set([...elements(document, stages.join(","))].map(node => node.localName))];
    return { components, ...layout() };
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
        const card = root.getElementById("latest-event");
        const ready = step === "reset" ?
          !sensor && !root.getElementById("workspace-body").hidden &&
            card.hidden && !card.textContent.trim() &&
            status.textContent !== "Sustained power rise" && root.textContent.includes("legacy-option") :
          visible(sensor) && sensor.value === -64 && visible(card.querySelector("button")) &&
            card.querySelector("bdi")?.textContent === "legacy-option" && card.scrollWidth <= card.clientWidth + 1;
        if (!ready) return null;
        // Home Assistant collapses the sidebar after the viewport changes.
        // Require the new width, drawer button and panel bounds together.
        const { viewport, page, left, right, menu } = layout();
        if (viewport !== width || page > width + 1 || left < -1 || right > width + 1 ||
            (width === 360 && !menu)) return null;
        return settings();
      }
      case "latest":
        return panel()?.querySelector("#latest-event button");
      case "event": {
        const root = panel();
        const row = root?.querySelector("#rises-rows .prepare-evidence");
        if (!row || row !== root.activeElement ||
            row.dataset.evidenceId !== root.querySelector("#latest-event button")?.value) return null;
        const box = row.getBoundingClientRect();
        return box.top >= 0 && box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth ? row : null;
      }
      case "views":
        return panel()?.getElementById("views-all");
      case "overview-tab":
        return width === 360 ? panel()?.querySelector('#view-list button[value="overview"]')
          : panel()?.getElementById("tab-overview");
      case "menu":
        return menu();
      case "current-sidebar":
        return find("#sidebar-panel-spectrum-observatory.selected", visible);
      case "config":
        return find("#sidebar-config:not(.selected)", visible);
      case "config-menu":
        return inside(inside(find("ha-config-dashboard"), "ha-menu-button"), "ha-icon-button");
      case "sidebar":
        return find("#sidebar-panel-spectrum-observatory:not(.selected)", visible);
      case "settings":
        return settings();
      case "back": {
        const page = find("ha-config-integration-page");
        const back = inside(page, "ha-icon-button-arrow-prev");
        return inside(back, "ha-icon-button");
      }
      case "configure": {
        const page = find("ha-config-integration-page");
        if (!page) return null;
        const entry = find("ha-config-entry-row",
          row => row.data?.entry?.domain === "spectrum_observatory", page);
        if (!entry?.manifest) return null;
        if (!entry.manifest.single_config_entry || find("ha-button",
          el => visible(el) && el.textContent.trim() === "Add hub", page)) {
          return { failure: "Home Assistant still offers to add another hub" };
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

  if (step === "overview" || step === "reset") {
    const text = panel()?.textContent;
    if (text?.includes("hidden-fixture-label") || text?.includes("private_fixture")) {
      return { failure: "The native panel exposes the sensor name" };
    }
  }
  const control = target();
  if (control?.failure) return control;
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
