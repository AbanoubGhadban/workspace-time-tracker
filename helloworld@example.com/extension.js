// ─────────────────────────────────────────────────────────────
// IMPORTS
// ─────────────────────────────────────────────────────────────
//
// GNOME 42 uses the "imports" system (not ESM "import" — that's GNOME 45+).
// These are NOT npm packages. They're GObject Introspection bindings
// loaded from system libraries at runtime.

// St = Shell Toolkit: GNOME Shell's widget library (labels, buttons, icons, boxes)
// Built on top of Clutter. Think of it as "the HTML/CSS of GNOME Shell."
const St = imports.gi.St;

// Clutter: the underlying scene graph / rendering / event library.
// St widgets are Clutter actors underneath. We use Clutter for
// event handling and layout constants.
const Clutter = imports.gi.Clutter;

// GObject: the C-based object system that all GTK/GNOME libraries use.
// We need it here to subclass PanelMenu.Button (register a GObject type).
const GObject = imports.gi.GObject;

// Main: the "main.py" of GNOME Shell. It holds references to everything:
//   Main.panel       → the top bar
//   Main.overview    → the Activities overview
//   Main.notify()    → show a notification
//   Main.layoutManager → screen layout
const Main = imports.ui.main;

// PanelMenu: base classes for buttons that live in the top panel.
// PanelMenu.Button is what system indicators (wifi, volume, battery) extend.
const PanelMenu = imports.ui.panelMenu;


// ─────────────────────────────────────────────────────────────
// THE PANEL BUTTON
// ─────────────────────────────────────────────────────────────
//
// We create a new GObject class that extends PanelMenu.Button.
// This is how every panel indicator in GNOME Shell works —
// the Wi-Fi icon, volume icon, battery icon are all PanelMenu.Button subclasses.

const HelloButton = GObject.registerClass(

    // First argument: metadata object (class name for GObject type system)
    { GTypeName: 'HelloButton' },

    // Second argument: the actual class
    class HelloButton extends PanelMenu.Button {

        // _init is the GObject constructor (NOT JavaScript's "constructor").
        // GObject uses _init because construction is a two-phase process:
        // 1. GObject allocates the object in C
        // 2. _init runs your JavaScript initialization
        _init() {
            // Call parent constructor.
            // Arguments:
            //   0.0  = menu alignment (0.0 = left, 0.5 = center, 1.0 = right)
            //   'HelloButton' = accessible name (for screen readers)
            super._init(0.0, 'HelloButton');

            // ─── Create a label widget ───
            // St.Label is like <span> in HTML.
            // It displays text in the panel.
            let label = new St.Label({
                text: 'Hello',

                // y_align: vertically center the text within the panel bar.
                // Without this, the text might sit at the top of the 32px panel.
                y_align: Clutter.ActorAlign.CENTER,
            });

            // ─── Add the label to the button ───
            // PanelMenu.Button inherits from St.Widget.
            // add_child() adds a widget inside this button.
            // When the panel renders, it will show our label.
            this.add_child(label);

            // ─── Connect click event ───
            // 'button-press-event' fires when the user clicks.
            // This is a Clutter event (remember: St widgets ARE Clutter actors).
            this.connect('button-press-event', () => {
                // Main.notify() shows a GNOME notification.
                // Arguments: (title, body)
                Main.notify('Hello World!', 'The extension is working.');
            });
        }
    }
);


// ─────────────────────────────────────────────────────────────
// EXTENSION LIFECYCLE
// ─────────────────────────────────────────────────────────────
//
// GNOME Shell manages extensions through THREE lifecycle functions:
//
//   init()    → Called ONCE when GNOME Shell first loads the extension.
//               Use for one-time setup. Do NOT touch the UI here.
//
//   enable()  → Called when the extension is turned on.
//               This is where you add your UI elements.
//               Also called after unlock (extensions are disabled on lock screen).
//
//   disable() → Called when the extension is turned off.
//               MUST remove everything you added. MUST clean up.
//               Also called on lock screen, screen blank, and when
//               the user disables the extension.
//
// Why this strict lifecycle?
// Because GNOME Shell is THE compositor — if an extension leaks memory
// or crashes, the entire desktop dies. The enable/disable contract
// ensures extensions can be safely loaded and unloaded.

class Extension {
    constructor() {
        // _indicator will hold our panel button instance
        this._indicator = null;
    }

    enable() {
        // Create our panel button
        this._indicator = new HelloButton();

        // Add it to the panel.
        // Main.panel.addToStatusArea(role, indicator, position, box)
        //
        //   role:      unique string ID (used to find/remove it later)
        //   indicator: the PanelMenu.Button instance
        //   position:  index in the box (0 = leftmost)
        //   box:       which section of the panel:
        //              'left'   = left of "Activities"
        //              'center' = middle (where the clock is)
        //              'right'  = right side (where system indicators are)
        Main.panel.addToStatusArea('hello-world-indicator', this._indicator, 0, 'right');
    }

    disable() {
        // destroy() removes the widget from the panel and frees resources.
        // Setting to null ensures no dangling references.
        if (this._indicator) {
            this._indicator.destroy();
            this._indicator = null;
        }
    }
}


// ─────────────────────────────────────────────────────────────
// ENTRY POINT
// ─────────────────────────────────────────────────────────────
//
// init() is the ONLY function GNOME Shell looks for when loading
// an extension. It MUST return an object with enable() and disable().

function init() {
    return new Extension();
}
