"use strict";

const jobProgress = document.querySelector("#job-progress[data-auto-refresh]");
if (jobProgress && Number(jobProgress.dataset.autoRefresh) > 0) {
  window.setTimeout(() => window.location.reload(), Number(jobProgress.dataset.autoRefresh) * 1000);
}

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
  const measurementFor = type => ({single_choice:"nominal",multiple_choice:"nominal",ordinal:"ordinal",boolean:"binary",short_text:"text",long_text:"text",evidence:"evidence"}[type]);
  const measurementLabel = level => ({nominal:"Nominal categories",ordinal:"Ordered categories",binary:"Binary",text:"Text",evidence:"Evidence spans"}[level]);
  function prepareConfig(value) {
    if (!Object.hasOwn(value, "decision_rules")) value.decision_rules = "Use only evidence in the target text. If several categories seem plausible, apply the most specific definition; do not infer missing information.";
    for (const field of value.fields) if (!Object.hasOwn(field, "measurement_level")) field.measurement_level = measurementFor(field.type);
  }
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
    input(root, "Decision rules for ambiguity and competing evidence", config.decision_rules, v => config.decision_rules = v, true);
    config.fields.forEach((field, index) => {
      const box = el("section", undefined, {class:"card field-editor"});
      box.append(el("h3", `Field ${index + 1}`));
      input(box, "Field key (stable lowercase identifier)", field.key, v => field.key = v);
      input(box, "Display label", field.label, v => field.label = v);
      select(box, "Field type", field.type, [["single_choice","Single choice"],["multiple_choice","Multiple choice"],["boolean","Yes / no"],["ordinal","Ordered scale"],["short_text","Short text"],["long_text","Long text"],["evidence","Evidence spans"]], v => {
        field.type = v;
        field.measurement_level = measurementFor(v);
        if (["single_choice","multiple_choice","ordinal"].includes(v)) field.choices ||= [{code:"yes",label:"Yes"},{code:"no",label:"No"}];
        else delete field.choices;
        draw();
      });
      box.append(el("p", `Measurement level: ${measurementLabel(field.measurement_level)} (set by field type).`));
      select(box, "Required", String(!!field.required), [["true","Required"],["false","Optional"]], v => field.required = v === "true");
      input(box, "Help text", field.help || "", v => field.help = v, true);
      if (["short_text","long_text","multiple_choice","evidence"].includes(field.type)) {
        for (const bound of ["min","max"]) input(box, `${bound === "min" ? "Minimum" : "Maximum"} characters/items (optional)`, field[bound], v => {
          if (v.trim() === "") delete field[bound]; else field[bound] = Number(v);
        });
      }
      for (const ruleName of ["visible_when","required_when"]) {
        const group = el("details"); group.append(el("summary", ruleName === "visible_when" ? "Conditional visibility" : "Conditional requirement"));
        const eligible = config.fields.slice(0,index).filter(f => ["boolean","single_choice","ordinal"].includes(f.type));
        select(group, "Earlier field", field[ruleName]?.field || "", [["","No condition"], ...eligible.map(f => [f.key,f.label])], v => {
          if (!v) delete field[ruleName];
          else {
            const prior = eligible.find(f => f.key === v);
            const firstValue = prior.type === "boolean" ? true : prior.choices[0].code;
            field[ruleName] = {field:v, equals:field[ruleName]?.field === v ? field[ruleName].equals : firstValue};
          }
          draw();
        });
        if (field[ruleName]) {
          const prior = eligible.find(f => f.key === field[ruleName].field);
          const values = prior?.type === "boolean" ? [[JSON.stringify(true),"Yes"],[JSON.stringify(false),"No"]]
            : (prior?.choices || []).map(choice => [JSON.stringify(choice.code), choice.label]);
          select(group, "When value is", JSON.stringify(field[ruleName].equals), values, v => field[ruleName].equals = JSON.parse(v));
        }
        box.append(group);
      }
      if (field.choices) {
        box.append(el("p", "Choices are ordered from lowest to highest for ordinal scales."));
        field.choices.forEach((choice, choiceIndex) => {
          const group = el("div", undefined, {class:"choice-editor"});
          for (const [key, title] of [["code","Code"],["label","Label"],["definition","Definition"],["include","Inclusion rules"],["exclude","Exclusion rules"],["examples","Examples / borderline cases"]]) input(group, title, choice[key] || "", v => choice[key] = v, !["code","label"].includes(key));
          const choiceActions = el("div", undefined, {class:"actions"});
          if (choiceIndex > 0) button(choiceActions, "Move choice up", () => [field.choices[choiceIndex-1],field.choices[choiceIndex]] = [choice,field.choices[choiceIndex-1]]);
          if (choiceIndex < field.choices.length - 1) button(choiceActions, "Move choice down", () => [field.choices[choiceIndex+1],field.choices[choiceIndex]] = [field.choices[choiceIndex],field.choices[choiceIndex+1]]);
          group.append(choiceActions);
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
    try { config = JSON.parse(source.value); if (!Array.isArray(config.fields)) throw Error("Fields must be a list"); prepareConfig(config); draw(); error.textContent=""; }
    catch (e) { error.textContent = `Cannot load visual editor: ${e.message}`; }
  }
  editor.addEventListener("submit", event => {
    const problems = [];
    let submitted;
    try { submitted = JSON.parse(source.value); prepareConfig(submitted); source.value = JSON.stringify(submitted, null, 2); }
    catch { submitted = null; } // YAML is validated by the server-side parser.
    if (submitted && Array.isArray(submitted.fields)) {
      if (!submitted.decision_rules?.trim()) problems.push("Add decision rules for ambiguous or competing evidence.");
      const keys = new Set();
      for (const field of submitted.fields) {
        if (keys.has(field.key)) problems.push(`Field key “${field.key}” is duplicated.`);
        keys.add(field.key);
        if (field.measurement_level !== measurementFor(field.type)) problems.push(`${field.label || field.key} has an incompatible measurement level.`);
        if (["single_choice","multiple_choice","ordinal"].includes(field.type)) {
          if (!Array.isArray(field.choices) || field.choices.length < 2) problems.push(`${field.label || field.key} needs at least two choices.`);
          for (const choice of field.choices || []) {
            for (const key of ["definition","include","exclude","examples"]) {
              if (!choice[key]?.trim()) problems.push(`${field.label || field.key}: add ${key} guidance for “${choice.label || choice.code}”.`);
            }
          }
        }
      }
    }
    if (problems.length) {
      event.preventDefault();
      error.textContent = `Fix these codebook issues before saving: ${[...new Set(problems)].join(" ")}`;
      error.focus?.();
    }
  });
  source.addEventListener("input", () => { root.replaceChildren(el("p", "Configuration text changed. Save it or reload the visual editor to continue visual editing.")); });
  document.querySelector("#load-builder").addEventListener("click", load);
  load();
}

const promptForm = document.querySelector("#prompt-editor");
if (promptForm) {
  const source = document.querySelector("#prompt-sections-json");
  const root = document.querySelector("#prompt-section-builder");
  const error = document.querySelector("#prompt-editor-error");
  const aliases = {system: document.querySelector("#system-prompt"), user: document.querySelector("#user-prompt")};
  let sections;

  function legacySections(systemPrompt, userPrompt) {
    return {
      system: {separator:"", sections:[{key:"system_legacy",label:"Existing system prompt",text:systemPrompt}]},
      user: {separator:"", sections:[{key:"user_legacy",label:"Existing user prompt",text:userPrompt}]},
    };
  }
  const compiled = target => sections[target].sections.map(section => section.text).join(sections[target].separator);
  function sync() {
    source.value = JSON.stringify(sections);
    aliases.system.value = compiled("system");
    aliases.user.value = compiled("user");
    const preview = root.querySelector("#compiled-prompt-sections");
    if (preview) preview.textContent = `System message\n${aliases.system.value}\n\nUser message\n${aliases.user.value}`;
    error.textContent = "";
  }
  function field(parent, title, value, multiline, change) {
    const label = el("label", title);
    const control = el(multiline ? "textarea" : "input");
    control.value = value ?? "";
    if (multiline) control.rows = 4;
    control.addEventListener("input", () => { change(control.value); sync(); });
    label.append(control); parent.append(label);
  }
  function action(parent, title, callback) {
    const control = el("button", title, {type:"button",class:"secondary"});
    control.addEventListener("click", () => { callback(); sync(); draw(); });
    parent.append(control);
  }
  function newSectionKey(target) {
    let number = 1;
    const keys = new Set(sections[target].sections.map(section => section.key));
    while (keys.has(`${target}_section_${number}`)) number++;
    return `${target}_section_${number}`;
  }
  function draw() {
    root.replaceChildren();
    for (const target of ["system","user"]) {
      const group = el("section", undefined, {class:"card prompt-message-editor"});
      group.append(el("h3", target === "system" ? "System message" : "User message"));
      field(group, `Separator between ${target} sections (exact text)`, sections[target].separator, true,
        value => sections[target].separator = value);
      sections[target].sections.forEach((section, index) => {
        const item = el("section", undefined, {class:"card prompt-section-editor"});
        item.append(el("h4", `${target === "system" ? "System" : "User"} section ${index + 1}`));
        field(item, "Section heading", section.label, false, value => section.label = value);
        field(item, `${target === "system" ? "System" : "User"} section: ${section.label || index + 1}`, section.text, true,
          value => section.text = value);
        const actions = el("div", undefined, {class:"actions"});
        if (index > 0) action(actions, `Move ${target} section ${index + 1} up`, () => {
          [sections[target].sections[index-1],sections[target].sections[index]] = [section,sections[target].sections[index-1]];
        });
        if (index < sections[target].sections.length - 1) action(actions, `Move ${target} section ${index + 1} down`, () => {
          [sections[target].sections[index+1],sections[target].sections[index]] = [section,sections[target].sections[index+1]];
        });
        action(actions, `Remove ${target} section ${section.label || index + 1}`, () => sections[target].sections.splice(index,1));
        item.append(actions); group.append(item);
      });
      action(group, `Add ${target} section`, () => sections[target].sections.push({
        key:newSectionKey(target),label:"New section",text:"",
      }));
      root.append(group);
    }
    const preview = el("details");
    preview.append(el("summary", "Compiled prompt templates"));
    preview.append(el("pre", `System message\n${aliases.system.value}\n\nUser message\n${aliases.user.value}`, {id:"compiled-prompt-sections"}));
    root.append(preview);
  }
  try {
    sections = JSON.parse(source.value || "null");
    if (!sections?.system || !sections?.user) sections = legacySections(aliases.system.value, aliases.user.value);
    sync(); draw();
  } catch (exception) {
    error.textContent = `Cannot load prompt sections: ${exception.message}`;
  }
  promptForm.addEventListener("submit", event => {
    sync();
    const problems = [];
    for (const target of ["system","user"]) {
      if (!sections[target].sections.length) problems.push(`Add at least one ${target} section.`);
      if (sections[target].sections.some(section => !section.label?.trim() || !section.text?.trim())) {
        problems.push(`Every ${target} section needs a heading and prompt text.`);
      }
    }
    if (problems.length) {
      event.preventDefault();
      error.textContent = problems.join(" ");
      error.focus?.();
    }
  });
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
