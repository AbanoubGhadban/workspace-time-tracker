const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;

const BUS_NAME = 'com.workspacetracker.Extension';
const OBJECT_PATH = '/com/workspacetracker/Extension';

const DBUS_IFACE = `
<node>
  <interface name="com.workspacetracker.Extension">
    <method name="GetActiveWorkspace">
      <arg type="i" direction="out" name="index"/>
    </method>
    <signal name="WorkspaceSwitched">
      <arg type="i" name="old_index"/>
      <arg type="i" name="new_index"/>
      <arg type="d" name="timestamp_ms"/>
    </signal>
  </interface>
</node>`;

class Extension {
    constructor() {
        this._dbusObj = null;
        this._busOwnerId = 0;
        this._wsSignalId = 0;
        this._currentWorkspace = 0;
    }

    enable() {
        this._currentWorkspace = global.workspace_manager.get_active_workspace_index();

        // Export D-Bus object
        this._dbusObj = Gio.DBusExportedObject.wrapJSObject(DBUS_IFACE, {
            GetActiveWorkspace: () => {
                return global.workspace_manager.get_active_workspace_index();
            },
        });
        this._dbusObj.export(Gio.DBus.session, OBJECT_PATH);

        this._busOwnerId = Gio.bus_own_name(
            Gio.BusType.SESSION,
            BUS_NAME,
            Gio.BusNameOwnerFlags.NONE,
            null, null, null
        );

        // Listen for workspace switches
        this._wsSignalId = global.workspace_manager.connect(
            'active-workspace-changed',
            () => this._onWorkspaceSwitched()
        );

        log('WorkspaceTracker: enabled');
    }

    disable() {
        if (this._wsSignalId) {
            global.workspace_manager.disconnect(this._wsSignalId);
            this._wsSignalId = 0;
        }
        if (this._dbusObj) {
            this._dbusObj.unexport();
            this._dbusObj = null;
        }
        if (this._busOwnerId) {
            Gio.bus_unown_name(this._busOwnerId);
            this._busOwnerId = 0;
        }

        log('WorkspaceTracker: disabled');
    }

    _onWorkspaceSwitched() {
        const oldIndex = this._currentWorkspace;
        const newIndex = global.workspace_manager.get_active_workspace_index();
        this._currentWorkspace = newIndex;

        if (this._dbusObj) {
            this._dbusObj.emit_signal(
                'WorkspaceSwitched',
                new GLib.Variant('(iid)', [oldIndex, newIndex, Date.now()])
            );
        }

        log(`WorkspaceTracker: ${oldIndex} -> ${newIndex}`);
    }
}

function init() {
    return new Extension();
}
