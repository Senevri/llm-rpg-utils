const base_url = "/api/v1"

function adjustTextareaHeight(textarea) {
    textarea.style.height = 'auto'; // Reset height to recalculate
    if (textarea.scrollHeight < 800) {
        textarea.style.height = textarea.scrollHeight + 'px';
    } else {
        textarea.style.height = '600px';
    }
}

function check_collapse(textarea) {
    if (!textarea) {
        return
    }
    if (textarea.classList.contains('show-textarea')) {
        adjustTextareaHeight(textarea);
    }
    else {
        textarea.style.height = "0px"
    }
}

function toggleTextareas(event, id) {

    console.log("event:" + event)
    console.log("id:" + id)
    _target = event.target.getAttribute('for')
    console.log("for:" + _target)
    if (_target === 'all') {
        // Show all textareas
        document.querySelectorAll('.textarea-container textarea').forEach(textarea => {
            console.log("area " + id)
            textarea.classList.toggle('show-textarea');
            textarea.classList.toggle('hide-textarea');
            check_collapse(textarea)


        });
    } else {
        _id = _target
        // Toggle individual textarea
        console.log("test: " + _id)
        const querystr = `#${_id}`
        console.log("query: " + querystr)
        const textarea = document.querySelector(querystr); // Directly select the textarea within the container
        // const textarea_div = event.target
        console.log(["textarea:", textarea])
        if (textarea) { // Check if textarea is found (important in case of typos or dynamic changes)
            textarea.classList.toggle('show-textarea'); // Use toggle to add/remove class
            textarea.classList.toggle('hide-textarea');
            check_collapse(textarea)

        }
        const querystr_cnt = ".textarea-container #div_" + _id
        console.log("query: " + querystr_cnt)
        const textarea_div = document.querySelector(querystr_cnt)
        console.log(["textarea_div:", textarea_div])

        check_collapse(textarea_div);
    }
}
function updateTextarea(text, id) {
    console.log("updateTextarea")
    console.log([text, id])
    const textarea = document.getElementById(id);
    if (textarea) {
        textarea.value = text;
        textarea.dispatchEvent(new Event('input'));
    }

}

function doGet(endpoint, type, params, cb_ok, cb_err) {
    const url = base_url + endpoint
    // console.log("doget", endpoint, type, params, cb_ok, cb_err)
    fetch(url)
        .then(async response => {
                const body = await response.text()
                // console.log("RAW BODY:", JSON.stringify(body), "length:", body.length);

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}: ${body}`);
                }

                return type === 'json' ? JSON.parse(body) : body;
            }
        )
        .then((out)=>cb_ok(out))
        .catch((err)=>cb_err(err));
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
            const body = await response.text()
            if (!response.ok) {
                updateStatus(response.statusText)
                throw new Error('Network response was not ok');
            }
            return body;
        })
        .then(response => cb_ok(response))
        .catch(error => cb_err(error));
}

function fetchTextareaContent(textarea) {
    doGet('/get_textarea_content/' + textarea.id, 'text',null,
        (text) => {
            //console.log("textarea txt", text)
            updateTextarea(text, textarea.id);

        },
        (error) => console.error('Error fetching ' + textarea.id + ' content:', error)
    )
    console.log()
}

function processConfig() {
    console.log("processConfig", document.appState)
    if (!document.appState.config) {
        console.log("no config")
        return
    }
    cfg = document.appState.config


    console.log("AAAA", cfg)
    for (k in cfg.textareas) {
        area = cfg.textareas[k]
        console.log(area)
        elem = document.getElementById(k)
        if (area.collapse === true) {
            elem.classList.remove("show-textarea")
            elem.classList.add("hide-textarea")
            target = document.querySelector("button[for="+k+"]")
            console.log(target)
            target.innerText = target.innerText== "▼" ? "◀" : "▼"

        }
    }
}

function getConfig() {
    doGet('/load_config', 'json', null,
        (cfg) => {
            console.log("getConfig:", cfg)
            document.appState.config = cfg
            processConfig()
        },
        (error) => {
            updateStatus("Error loading config: " + error)
        }
    )
}


function updateConfig(text, area) {
    const data = {
        content: text,
        area: area,
    }
    updateStatus("updating config" + area + "...")
    doPost(data, '/update_config',
        ()=> {
            updateStatus("ok"),
            document.querySelectorAll('textarea').forEach(textarea => {
                if (textarea.id != area) {
                    fetchTextareaContent(textarea)
                    check_collapse(textarea)
                }
            })
        },
        (error) => {console.error('Error updating ' + area + ' content:', error)},
        null
    );
}

function try_update_textareas(config_text) {
    updateConfig(config_text, "textarea_config")
    // const lines = config_text.split('\n');

    // lines.forEach(line => {
    //     if (line[0] == "#") {
    //         return
    //     }
    //     const parts = line.split('=');
    //     if (parts.length === 3) {
    //         const id = parts[1].trim();
    //         const textarea = document.querySelector(`#${id}`);
    //         if (textarea) {
    //             console.log(textarea)
    //             //label.setAttribute('', )
    //         }
    //     }
    // });
}


function sendTextareaContent(text, area) {
    console.log("sendTextareaContent")
    console.log([text, area])
    const data = {
        content: text,
        area: area,
    }
    updateStatus("saving " + area + "...")
    doPost(
        data,
        '/update_textarea_content',
        () => updateStatus("saved " + area + " successfully"),
        (error) => console.error('Error updating ' + area + ' content:', error),
        null
    )

}

function extractSection(template, start, end) {
    const startIndex = template.indexOf(start);
    if (startIndex === -1) return "";

    const contentStart = startIndex + start.length;
    const endIndex = template.indexOf(end, contentStart);
    if (endIndex === -1) return "";

    return template.slice(contentStart, endIndex).trim();
}



function getPinned(){
    target = document.querySelector("label[uuid='Pinned']").getAttribute('for')
    template = document.getElementById(target).value
    header = extractSection(template, '[HEADER_START]', '[HEADER_END]')
    footer = extractSection(template, '[FOOTER_START]', '[FOOTER_END]')
    return {
        header: header,
        footer: footer
    }
}


function sendMessage(message) {
    const send_pinned = document.querySelector("#include-pinned").toggle == "on"
    const pinned = send_pinned ? getPinned() :{ header: "", footer: ""}
    console.log(pinned)

    const data = {content: message, role: "user", header: pinned.header, footer: pinned.footer}
    updateStatus("posting " + message + "...")
    console.log(data)
    doPost(data, '/message',
        () => {
            updateStatus("Posted!")
            document.getElementById("userinput").value=""
        },
        (error) => updateStatus("Error! " + error), null
    )
}


function updateStatus(new_status) {
    elem = document.getElementById("laststatus")
    elem.textContent = new_status
}


function loadlabels(event, params) {
    console.log("loadlabels")
    const config_textarea = document.getElementById("textarea_config")
    if (config_textarea) {
        const config_text = config_textarea.value
        jsonobj = doPost({
            content: config_text,
            area: ""}, "/extra/get_json",
            (response) => {
                // console.log("labels response", response)
                console.log(typeof response, response);
                const areas = JSON.parse(response);
                console.log(typeof areas, areas);

                console.log("labels areas", areas, areas.textareas)
                for (id in areas.textareas) {
                    console.log(id)
                    const labelText = areas.textareas[id].label
                    const label = document.querySelector(`label[for="${id}"]`);
                    if (label) {
                        label.textContent = labelText;
                        label.setAttribute('uuid', labelText)
                    }
                }
            },
            (err)=>{
                console.log(err)

            }),
            'json'
        }
}

async function heartbeat() {
    try {
        const response = await fetch("/api/v1/heartbeat");
        // Handle response
    } catch (error) {
        console.warn(error);
    } finally {
        setTimeout(heartbeat, 5000);
    }
}

function configToggle(target){
    target.toggle = target.toggle == "on" ? "off" : "on"
    target.innerText = target.toggle == "on" ? "🟢" : "🔘"
    console.log("toggle", target.toggle)
}


document.addEventListener('DOMContentLoaded', function () {
    document.appState = {
        config: null,

    }
    const elem_functions = [
        {
            selector: "#btn_toggle_all",
            event: "click",
            evnt_fn: (event, params) => {
                elem = document.getElementById("btn_toggle_all")
                v = elem.innerText
                v = v == "Show All" ? "Hide All" : "Show All"
                elem.innerText = v

                toggleTextareas(event, params)
            },

            params: "all"
        },
        {
            multi: true,
            selector: "button.toggle-btn",
            event: "click",
            evnt_fn: (event, params) => {
                console.log("params: " + params)
                const target = event.target
                const id = target.getAttribute('for')
                target.innerText = target.innerText== "▼" ? "◀" : "▼"
                toggleTextareas(event, id)
            }

        },
        {
            multi: true,
            selector: "button.save-btn",
            event: "click",
            evnt_fn: (event, params) => {
                console.log("params: " + params)
                const target = event.target
                const id = target.getAttribute('for')
                content = document.getElementById(id).value
                sendTextareaContent(content, id)
            }

        },
        {
            multi: true,
            selector: "button.send-btn",
            event: "click",
            evnt_fn: (event, params) => {
                console.log("params: " + params)
                const target = event.target
                const id = target.getAttribute('for')
                content = document.getElementById(id).value
                sendMessage(content, id)
            }

        },
        {
            multi: true,
            selector: "label",
            event: "click",
            evnt_fn: (event, params) => {
                const target = event.target
                const id = target.getAttribute('for')
                toggleTextareas(event, id)
            }
        },
        {
            multi: true,
            selector: "textarea",
            event: "input",
            evnt_fn: (event, params) => {
                const target = event.target
                const id = target.id
                const value = target.value
                // sendTextareaContent(target.value, target.id)
            }
        },
        {
            selector: "#textarea_config",
            event: "input",
            evnt_fn: (event, params) => {
                console.log("loadlabels lambda")
                loadlabels(event, params)
                try_update_textareas(event.target.value)
            },
            params: "all"


        },
        {
            multi: true,
            selector: "button.config-toggle",
            event: "click",
            evnt_fn: (event, params) => {
                configToggle(event.target)
            }
        }
    ]



    for (const o of elem_functions) {
        var elems
        console.log(o)
        if (o.multi) {
            elems = document.querySelectorAll(o.selector)
        }
        else {
            const elem = document.querySelector(o.selector)
            elems = [elem]
            console.log(["sempai", elem])
        }
        for (const elem of elems) {
            if (elem) {
                console.log(o.evnt_fn)
                elem.addEventListener(o.event, (event) => o.evnt_fn(event, o.params))
            }
            else {
                console.error(`Element with selector ${o.selector} not found.`);
            }
        }
    }
    // document.querySelectorAll('label').forEach(label => {
    //     label.addEventListener('click', function () {
    //         target = label.getAttribute('for')
    //         toggleTextareas(target)
    //     })
    // })

    configtoggles = document.querySelectorAll(".config-toggle")
    configtoggles.forEach(
        (t) =>
        configToggle(t) // initialze
    )

    getConfig()
    console.log("appstate", document.appState.config)

    const textareas = document.querySelectorAll("textarea")
    textareas.forEach(textarea => {
        fetchTextareaContent(textarea)
        textarea.addEventListener('input', function () {
            adjustTextareaHeight(this);
        });
        // Adjust height on initial load as well if there's default content
        adjustTextareaHeight(textarea);
    });

    // heartbeat(); // Run immediately

});
