"use strict";

const el = (tag, text, attrs = {}) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
};

const editor = document.querySelector("#study-editor");
if (editor) {
  const source = document.querySelector("#study-json");
  const root = document.querySelector("#study-builder");
  const error = document.querySelector("#builder-error");
  let config;
  const sync = () => { source.value = JSON.stringify(config, null, 2); error.textContent = ""; };
  function input(parent, title, value, change, multiline = false) {
    const label = el("label", title);
    const node = el(multiline ? "textarea" : "input");
    node.value = value ?? "";
    if (multiline) node.rows = 3;
    node.addEventListener("input", () => { change(node.value); sync(); });
    label.append(node); parent.append(label);
    return node;
  }
  function select(parent, title, value, options, change) {
    const label = el("label", title), node = el("select");
    for (const [key, text] of options) {
      const option = el("option", text, {value:key}); option.selected = key === value; node.append(option);
    }
    node.addEventListener("change", () => { change(node.value); sync(); });
    label.append(node); parent.append(label);
  }
  function button(parent, title, action) {
    const node = el("button", title, {type:"button", class:"secondary"});
    node.addEventListener("click", () => { action(); sync(); draw(); }); parent.append(node);
  }
  function draw() {
    root.replaceChildren();
    input(root, "Study name", config.name, v => config.name = v);
    input(root, "Research question", config.question, v => config.question = v, true);
    input(root, "Coding instructions", config.instructions, v => config.instructions = v, true);
    config.fields.forEach((field, index) => {
      const box = el("section", undefined, {class:"card field-editor"});
      box.append(el("h3", `Field ${index + 1}`));
      input(box, "Field key (stable lowercase identifier)", field.key, v => field.key = v);
      input(box, "Display label", field.label, v => field.label = v);
      select(box, "Field type", field.type, [["single_choice","Single choice"],["multiple_choice","Multiple choice"],["boolean","Yes / no"],["ordinal","Ordered scale"],["short_text","Short text"],["long_text","Long text"],["evidence","Evidence spans"]], v => {
        field.type = v;
        if (["single_choice","multiple_choice","ordinal"].includes(v)) field.choices ||= [{code:"yes",label:"Yes"},{code:"no",label:"No"}];
        else delete field.choices;
        draw();
      });
      select(box, "Required", String(!!field.required), [["true","Required"],["false","Optional"]], v => field.required = v === "true");
      input(box, "Help text", field.help || "", v => field.help = v, true);
      if (["short_text","long_text","multiple_choice","evidence"].includes(field.type)) {
        for (const bound of ["min","max"]) input(box, `${bound === "min" ? "Minimum" : "Maximum"} characters/items (optional)`, field[bound], v => {
          if (v.trim() === "") delete field[bound]; else field[bound] = Number(v);
        });
      }
      for (const ruleName of ["visible_when","required_when"]) {
        const group = el("details"); group.append(el("summary", ruleName === "visible_when" ? "Conditional visibility" : "Conditional requirement"));
        select(group, "Earlier field", field[ruleName]?.field || "", [["","No condition"], ...config.fields.slice(0,index).map(f => [f.key,f.label])], v => {
          if (!v) delete field[ruleName]; else field[ruleName] = {field:v, equals:field[ruleName]?.equals ?? true};
          draw();
        });
        if (field[ruleName]) input(group, "Equals (choice code, true or false)", String(field[ruleName].equals), v => field[ruleName].equals = v === "true" ? true : v === "false" ? false : v);
        box.append(group);
      }
      if (field.choices) {
        box.append(el("p", "Choices are ordered from lowest to highest for ordinal scales."));
        field.choices.forEach((choice, choiceIndex) => {
          const group = el("div", undefined, {class:"choice-editor"});
          for (const [key, title] of [["code","Code"],["label","Label"],["definition","Definition"],["include","Inclusion rules"],["exclude","Exclusion rules"],["examples","Examples / borderline cases"]]) input(group, title, choice[key] || "", v => choice[key] = v, !["code","label"].includes(key));
          button(group, "Remove choice", () => field.choices.splice(choiceIndex,1));
          box.append(group);
        });
        button(box, "Add choice", () => field.choices.push({code:`choice_${field.choices.length+1}`,label:"New choice",definition:""}));
      }
      const actions = el("div", undefined, {class:"actions"});
      if (index > 0) button(actions, "Move up", () => [config.fields[index-1],config.fields[index]] = [field,config.fields[index-1]]);
      button(actions, "Remove field", () => config.fields.splice(index,1));
      box.append(actions); root.append(box);
    });
    button(root, "Add field", () => config.fields.push({key:`field_${config.fields.length+1}`,label:"New field",type:"short_text",required:false,help:""}));
  }
  function load() {
    try { config = JSON.parse(source.value); if (!Array.isArray(config.fields)) throw Error("Fields must be a list"); draw(); error.textContent=""; }
    catch (e) { error.textContent = `Cannot load visual editor: ${e.message}`; }
  }
  source.addEventListener("input", () => { root.replaceChildren(el("p", "Configuration text changed. Save it or reload the visual editor to continue visual editing.")); });
  document.querySelector("#load-builder").addEventListener("click", load);
  load();
}

const form = document.querySelector("#annotation-form");
if (form) {
  const revision = form.querySelector('[name="revision"]');
  const status = document.querySelector("#save-status");
  let timer, pending = Promise.resolve(), changed = 0, saved = 0, submitting = false, conflict = false;
  const dataValue = key => {
    const controls = [...form.elements].filter(c => c.name === `field_${key}`);
    if (controls[0]?.type === "checkbox") return controls.filter(c => c.checked).map(c => c.value);
    const value = controls[0]?.value;
    return value === "true" ? true : value === "false" ? false : value === "" ? null : value;
  };
  function visibility() {
    for (const group of form.querySelectorAll("[data-visible]")) {
      const rule = JSON.parse(group.dataset.visible);
      group.hidden = !!rule && dataValue(rule.field) !== rule.equals;
    }
  }
  async function save() {
    if (conflict || submitting || changed === saved) return;
    const sequence = changed;
    const payload = new FormData(form); payload.set("action", "draft");
    status.textContent = "Saving draft…";
    try {
      const response = await fetch(location.pathname, {method:"POST",body:payload,headers:{"X-Autosave":"1"}});
      if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) throw Error("Save failed. Keep this page open; check your session, fields, or concurrent edits before submitting.");
      const result = await response.json(); revision.value = result.revision; saved = sequence;
      status.textContent = `Draft saved · revision ${result.revision}`;
    } catch(e) { conflict = true; status.textContent = e.message; }
  }
  function dirty() {
    changed++; visibility(); clearTimeout(timer);
    if (!conflict) timer = setTimeout(() => { pending = pending.then(save); },1200);
  }
  form.addEventListener("input", dirty); form.addEventListener("change", visibility);
  form.addEventListener("submit", async event => {
    event.preventDefault(); clearTimeout(timer); submitting = true;
    const action = event.submitter?.value || "draft";
    await pending;
    if (conflict) { submitting=false; status.textContent="Autosave failed. Copy your work before reloading to resolve the conflict."; return; }
    const hidden = el("input", undefined, {type:"hidden",name:"action",value:action}); form.append(hidden);
    form.submit();
  });
  window.addEventListener("beforeunload", event => { if (!submitting && changed !== saved) { event.preventDefault(); event.returnValue=""; } });
  for (const button of form.querySelectorAll("[data-add-evidence]")) button.addEventListener("click", () => {
    const selected = window.getSelection(), text = document.querySelector("#record-text");
    if (!selected.rangeCount || selected.isCollapsed || !text.contains(selected.anchorNode) || !text.contains(selected.focusNode)) { status.textContent="Select a passage within the record text first."; return; }
    const range = selected.getRangeAt(0), before = range.cloneRange();
    before.selectNodeContents(text); before.setEnd(range.startContainer, range.startOffset);
    const passage = range.toString(), start = Array.from(before.toString()).length;
    const input = form.querySelector(`[data-evidence="${button.dataset.addEvidence}"]`);
    let spans;
    try { spans = JSON.parse(input.value) || []; if (!Array.isArray(spans)) throw Error(); }
    catch { status.textContent="Clear or correct the evidence JSON first."; return; }
    spans.push({start,end:start+Array.from(passage).length,text:passage});
    input.value=JSON.stringify(spans); dirty();
  });
  for (const button of form.querySelectorAll("[data-clear-evidence]")) button.addEventListener("click", () => { form.querySelector(`[data-evidence="${button.dataset.clearEvidence}"]`).value="null"; dirty(); });
  visibility();
}
