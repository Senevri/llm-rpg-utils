from pywinauto import Desktop

desktop = Desktop(backend="uia")

for w in desktop.windows():
    print(w.window_text(), w.class_name())
    browser = w
    if "Thorium" in w.window_text():
        break

browser = desktop.window(
    handle=browser_hwnd
)

browser.print_control_identifiers()

edits = browser.descendants(control_type="Edit")

for e in edits:
    print(
        e.window_text(),
        e.element_info.name,
        e.element_info.automation_id,
        e.rectangle()
    )

urlbar = browser.child_window(
    control_type="Edit",
    title="Address and search bar"
)

print(urlbar.get_value())

tabs = browser.descendants(control_type="TabItem")

for tab in tabs:
    print(
        tab.window_text(),
        tab.element_info.name,
        tab.rectangle()
    )

for tab in tabs:
    try:
        selected = tab.iface_selection_item.CurrentIsSelected
    except Exception:
        selected = None

    print(tab.element_info.name, selected)

def inspect_browser(browser):
    for e in browser.descendants():
        try:
            info = e.element_info
            print({
                "name": info.name,
                "type": info.control_type,
                "automation_id": info.automation_id,
                "class_name": info.class_name,
                "rect": e.rectangle(),
            })
        except Exception:
            continue