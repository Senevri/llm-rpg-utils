const base_url = "/api/v1";

function adjustTextareaHeight(textarea) {

    textarea.style.height = 'auto';
    if (textarea.scrollHeight < 500) {
        textarea.style.height = textarea.scrollHeight + 'px';
    } else {
        textarea.style.height = '500px';
    }
}

function setSectionCollapsed(section, collapsed) {
    if (collapsed) {
        section.classList.add('collapsed');
    } else {
        section.classList.remove('collapsed');
    }
    const textarea = section.querySelector('textarea');
    if (textarea && !collapsed) {
        adjustTextareaHeight(textarea);
    }
    const toggleBtn = section.querySelector('.toggle-indicator');
    if (toggleBtn) {
        toggleBtn.textContent = collapsed ? '▶' : '▼';
    }
}

function toggleSection(section) {
    const isCollapsed = section.classList.contains('collapsed');
    setSectionCollapsed(section, !isCollapsed);
}

function toggleAllSections(show) {
    document.querySelectorAll('.textarea-section').forEach(section => {
        setSectionCollapsed(section, !show);
    });
    const btn = document.getElementById('btn_toggle_all');
    if (btn) {
        btn.textContent = show ? 'Hide All' : 'Show All';
    }
}

function updateTextareaByLabel(text, label){

    console.log(label)
    const label_span=document.querySelector('span[uuid="'+label+'"]')
    if (!label_span) {
        console.log("Label not found", label)
    }
    const textarea_id=label_span.getAttribute("for")
    // document.querySelector('span[uuid="Log"]').getAttribute('for')
    const textarea = document.getElementById(textarea_id)
    if  (textarea) {
        orig_textarea = textarea.value
        if (orig_textarea == text){
            return
        }
        textarea.value = text
        textarea.dispatchEvent(new Event('input'))
        textarea.scrollTop = textarea.scrollHeight;
    }


}

function updateTextarea(text, id) {
    const textarea = document.getElementById(id);
    if (textarea) {
        textarea.value = text;
        textarea.dispatchEvent(new Event('input'));
    }
}

function doGet(endpoint, type, params, cb_ok, cb_err) {
    const url = base_url + endpoint;
    fetch(url)
        .then(async response => {
            const body = await response.text();
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${body}`);
            }
            return type === 'json' ? JSON.parse(body) : body;
        })
        .then((out) => cb_ok(out))
        .catch((err) => cb_err(err));
}

function doPost(data, endloc, cb_ok, cb_err, type) {
    fetch(base_url + endloc, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(data),
    })
        .then(async response => {
            const body = await response.text();
            if (!response.ok) {
                updateStatus(response.statusText);
                throw new Error('Network response was not ok');
            }
            return body;
        })
        .then(response => cb_ok(response))
        .catch(error => cb_err(error));
}

function fetchTextareaContent(textarea) {
    doGet('/get_textarea_content/' + textarea.id, 'text', null,
        (text) => {
            updateTextarea(text, textarea.id);
        },
        (error) => console.error('Error fetching ' + textarea.id + ' content:', error)
    );
}

function processConfig() {
    if (!document.appState.config) {
        return;
    }
    const cfg = document.appState.config;
    for (const k in cfg.textareas) {
        const area = cfg.textareas[k];
        const section = document.getElementById('section_' + k);
        if (area.collapse === true && section) {
            setSectionCollapsed(section, true);
        }
        // Update label from config
        if (area.label) {
            const label = document.getElementById('label_' + k);
            if (label) {
                label.textContent = area.label;
                label.setAttribute('uuid', area.label);
                //LLMS SUCK
                label.setAttribute('for', k)
            }
        }
    }
}

function getConfig() {
    doGet('/load_config', 'json', null,
        (cfg) => {
            document.appState.config = cfg;
            processConfig();
        },
        (error) => {
            updateStatus("Error loading config: " + error);
        }
    );
}

function updateConfig(text, area) {
    const data = {
        content: text,
        area: area,
    };
    updateStatus("updating config " + area + "...");
    doPost(data, '/update_config',
        () => {
            updateStatus("ok");
            document.querySelectorAll('textarea').forEach(textarea => {
                if (textarea.id != area) {
                    fetchTextareaContent(textarea);
                }
            });
        },
        (error) => { console.error('Error updating ' + area + ' content:', error); },
        null
    );
}

function try_update_textareas(config_text) {
    updateConfig(config_text, "textarea_config");
}

function sendTextareaContent(text, area) {
    const data = {
        content: text,
        area: area,
    };
    updateStatus("saving " + area + "...");
    doPost(
        data,
        '/update_textarea_content',
        () => updateStatus("saved " + area + " successfully"),
        (error) => console.error('Error updating ' + area + ' content:', error),
        null
    );
}

function extractSection(template, start, end) {
    const startIndex = template.indexOf(start);
    if (startIndex === -1) return "";
    const contentStart = startIndex + start.length;
    const endIndex = template.indexOf(end, contentStart);
    if (endIndex === -1) return "";
    return template.slice(contentStart, endIndex).trim();
}

function getPinned() {
    const target = document.querySelector("span[uuid='Pinned']")
    // LLMS SUCK
    if (!target) return { header: "", footer: "" };
    const forAttr = target.getAttribute('for');
    const template = document.getElementById(forAttr)?.value || "";
    const header = extractSection(template, '[HEADER_START]', '[HEADER_END]');
    const footer = extractSection(template, '[FOOTER_START]', '[FOOTER_END]');
    return { header, footer };
}

function sendMessage(message) {
    const includePinned = document.querySelector("#include-pinned")?.checked ?? false;
    let pinned = includePinned ? getPinned() : { header: "", footer: "" };
    if (!includePinned) {
        const guards = document.appState.config.messageguards
        if (guards) {
            pinned = {header: guards.prefix, footer: guards.postfix}
        }
    }

    const data = { content: message, role: "user", header: pinned.header, footer: pinned.footer };
    updateStatus("posting " + message + "...");
    doPost(data, '/message',
        () => {
            updateStatus("Posted!");
            const userinput = document.getElementById("userinput");
            if (userinput) userinput.value = "";
        },
        (error) => updateStatus("Error! " + error), null
    );
}

function updateStatus(new_status) {
    const elem = document.getElementById("laststatus");
    if (elem) elem.textContent = new_status;
}

function loadlabels(event, params) {
    const config_textarea = document.getElementById("textarea_config");
    if (!config_textarea) return;
    const config_text = config_textarea.value;
    doPost({ content: config_text, area: "" }, "/extra/get_json",
        (response) => {
            const areas = JSON.parse(response);
            for (const id in areas.textareas) {
                const labelText = areas.textareas[id].label;
                const label = document.getElementById('label_' + id);
                if (label) {
                    label.textContent = labelText;
                    label.setAttribute('uuid', labelText);
                }
            }
        },
        (err) => { console.log(err); },
        'json'
    );
}

async function heartbeat() {
    try {
        const response = await fetch("/api/v1/heartbeat");
        const statusEl = document.getElementById("status-connection");
        if (statusEl) {
            statusEl.textContent = "● Connected";
            statusEl.style.color = "var(--accent-green)";
        }
        content = await response.text()
        if (content) {
            //console.log(content)
            updateTextareaByLabel(JSON.parse(content).logview, "Log")
        }
    } catch (error) {
        const statusEl = document.getElementById("status-connection");
        if (statusEl) {
            statusEl.textContent = "● Disconnected";
            statusEl.style.color = "var(--accent-red)";
        }
        console.warn(error);
    } finally {
        setTimeout(heartbeat, 5000);
    }
}

function updateTime() {
    const timeEl = document.getElementById("status-time");
    if (timeEl) {
        timeEl.textContent = new Date().toLocaleTimeString();
    }
}

function configToggle(target) {
    target.toggle = target.toggle == "on" ? "off" : "on";
    target.innerText = target.toggle == "on" ? "🟢" : "🔘";
}

document.addEventListener('DOMContentLoaded', function () {
    document.appState = { config: null };

    // Toggle all button
    const btnToggleAll = document.getElementById("btn_toggle_all");
    if (btnToggleAll) {
        btnToggleAll.addEventListener('click', function (event) {
            const v = btnToggleAll.textContent;
            const show = v == "Show All";
            btnToggleAll.textContent = show ? "Hide All" : "Show All";
            toggleAllSections(show);
        });
    }

    // Section header click (toggle collapse)
    document.querySelectorAll('.section-header').forEach(header => {
        header.addEventListener('click', function (event) {
            // Don't toggle if clicking on a button or label/input inside
            if (event.target.closest('button, label, input')) return;
            const section = header.closest('.textarea-section');
            if (section) toggleSection(section);
        });
    });

    // Toggle buttons
    document.querySelectorAll('.toggle-indicator').forEach(btn => {
        btn.addEventListener('click', function (event) {
            event.stopPropagation();
            const section = btn.closest('.textarea-section');
            if (section) toggleSection(section);
        });
    });

    // Save buttons
    document.querySelectorAll('.save-btn').forEach(btn => {
        btn.addEventListener('click', function (event) {
            event.stopPropagation();
            const id = btn.getAttribute('for');
            const textarea = document.getElementById(id);
            if (textarea) {
                sendTextareaContent(textarea.value, id);
            }
        });
    });

    // Send button
    document.querySelectorAll('.send-btn').forEach(btn => {
        btn.addEventListener('click', function (event) {
            event.stopPropagation();
            const id = btn.getAttribute('for');
            const textarea = document.getElementById(id);
            if (textarea) {
                sendMessage(textarea.value);
            }
        });
    });

    // Config toggle (the include-pinned checkbox)
    const includePinned = document.getElementById("include-pinned");
    if (includePinned) {
        includePinned.addEventListener('change', function () {
            // checkbox state is automatically tracked via .checked
        });
    }

    // Textarea input - auto-resize
    document.querySelectorAll('textarea').forEach(textarea => {
        textarea.addEventListener('input', function () {
            adjustTextareaHeight(this);
        });
        adjustTextareaHeight(textarea);
    });

    // Config textarea input - live label updates
    const configTextarea = document.getElementById("textarea_config");
    if (configTextarea) {
        configTextarea.addEventListener('input', function (event) {
            loadlabels(event, null);
            try_update_textareas(event.target.value);
        });
    }

    // Initialize config toggles (legacy)
    document.querySelectorAll(".config-toggle").forEach(t => configToggle(t));

    // Load initial config
    getConfig();

    // Fetch initial content for all textareas
    document.querySelectorAll('textarea').forEach(textarea => {
        fetchTextareaContent(textarea);
    });

    // Start heartbeat and time update
    heartbeat();
    updateTime();
    setInterval(updateTime, 1000);
});
