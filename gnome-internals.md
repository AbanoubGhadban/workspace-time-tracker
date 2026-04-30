# How GNOME Works: From C Libraries to JavaScript Extensions

This article explains the entire technology stack that powers GNOME Shell and its
extensions. We start from the very bottom (C, shared libraries) and work our way
up to how your JavaScript extension code runs inside the compositor.

Every file path in this article is real, taken from this machine (Ubuntu 22.04.5,
GNOME Shell 42.9).

---

## Part 1: C and Shared Libraries — The Foundation of Everything

### What is a C Library?

A C library is a collection of pre-compiled functions packaged into a file. Instead
of every program re-implementing "how to open a file" or "how to sort a list," they
link against a library that already has these functions.

There are two types:

**Static libraries** (`.a` files): The library's code is **copied into** your
program at compile time. Your program becomes one big self-contained binary.

```
libmath.a + your_program.c → compile → your_program (contains libmath code inside)
```

**Shared libraries** (`.so` files — "shared object"): The library stays as a
**separate file** on disk. Your program loads it at **runtime**. Multiple programs
can share the same `.so` in memory.

```
your_program → at runtime, loads → /usr/lib/libmath.so (shared by everyone)
```

GNOME uses shared libraries exclusively. Here are real ones on your system:

```
/usr/lib/x86_64-linux-gnu/libglib-2.0.so.0       ← GLib (core utilities)
/usr/lib/x86_64-linux-gnu/libgobject-2.0.so.0     ← GObject (object system)
/usr/lib/x86_64-linux-gnu/libgio-2.0.so.0         ← GIO (I/O, D-Bus)
/usr/lib/x86_64-linux-gnu/libclutter-1.0.so.0     ← Clutter (scene graph)
/usr/lib/x86_64-linux-gnu/libmutter-10.so.0       ← Mutter (compositor)
/usr/lib/gnome-shell/libst-1.0.so                 ← St (Shell Toolkit)
/usr/lib/gnome-shell/libgnome-shell.so             ← GNOME Shell itself
```

### How a C Program Uses a Shared Library

Let's say you want to use GLib's hash table. In C, you'd do:

```c
// your_program.c
#include <glib.h>    // ← header file: tells the compiler what functions exist

int main() {
    // GLib function — the code lives in libglib-2.0.so, not in your binary
    GHashTable *table = g_hash_table_new(g_str_hash, g_str_equal);
    g_hash_table_insert(table, "name", "Alice");

    char *value = g_hash_table_lookup(table, "name");
    g_print("Value: %s\n", value);  // prints "Value: Alice"

    g_hash_table_destroy(table);
    return 0;
}
```

Compile:
```bash
gcc your_program.c -o your_program $(pkg-config --cflags --libs glib-2.0)
#                                    ↑
#                    pkg-config tells gcc where to find
#                    glib's headers and .so file
```

When you run `your_program`, the OS does this:

```
1. OS loads your_program into memory
2. OS sees it needs libglib-2.0.so.0
3. OS finds /usr/lib/x86_64-linux-gnu/libglib-2.0.so.0
4. OS loads that .so into memory (or reuses it if already loaded by another program)
5. OS connects your program's calls to the actual functions in the .so
6. Your program runs
```

This connecting step is called **dynamic linking**, done by the **dynamic linker**
(`/lib64/ld-linux-x86-64.so.2`).

### Header Files — The Menu of a Library

A `.so` file contains compiled machine code — just binary instructions. Your
compiler doesn't know what functions are inside it or what arguments they take.

**Header files** (`.h`) solve this. They declare the functions, types, and
constants a library offers. They're the "menu" — they tell you what's available
without containing the actual food (implementation).

```
/usr/include/glib-2.0/glib.h               ← main GLib header
/usr/include/glib-2.0/glib/ghash.h          ← hash table declarations
/usr/include/glib-2.0/glib/glist.h          ← linked list declarations
```

Example of what's inside a header:

```c
// ghash.h (simplified)

// This declares the TYPE — but doesn't show its internal fields.
// You can only interact with it through functions.
// This is called an "opaque type."
typedef struct _GHashTable GHashTable;

// These declare the FUNCTIONS — their names, argument types, return types.
// The actual code is in libglib-2.0.so.
GHashTable* g_hash_table_new     (GHashFunc hash_func, GEqualFunc key_equal_func);
void        g_hash_table_insert  (GHashTable *table, gpointer key, gpointer value);
gpointer    g_hash_table_lookup  (GHashTable *table, gconstpointer key);
void        g_hash_table_destroy (GHashTable *table);
```

The header tells the compiler: "these functions exist, they take these arguments,
they return these types." The compiler trusts this. At runtime, the dynamic linker
finds the actual machine code in the `.so`.

### Versioning

Notice the `.so` files have version numbers:

```
libglib-2.0.so.0 → libglib-2.0.so.0.7200.4
                    ↑                ↑
                    major version    minor (72.04 = GLib 2.72.4)
```

This allows multiple versions to coexist. A program compiled against GLib 2.70
can run on a system with GLib 2.72 because the **major version** (0) didn't change —
meaning the API is compatible.


---

## Part 2: The Problem — C Has No Objects

C is a minimal language. It has:
- Functions
- Structs (groups of data fields)
- Pointers
- That's roughly it

C does NOT have:
- Classes
- Inheritance ("class Dog extends Animal")
- Methods on objects ("dog.bark()")
- Signals/events ("when this happens, call that")
- Runtime type checking ("is this variable a Dog or a Cat?")
- Automatic memory management (garbage collection)

But building a desktop environment requires ALL of these. Consider a GUI button:

```
A button IS a widget (inheritance)
A button HAS properties: label, icon, sensitivity (properties)
A button EMITS events: "clicked", "pressed", "released" (signals)
A button must be DESTROYED when its window closes (lifecycle management)
Multiple languages need to CREATE and USE buttons (language bindings)
```

You could build this in C with raw structs and function pointers, but every
library would invent its own incompatible system. GNOME needed a **standard**
object system that every library could share.

### How C Structs Work (and Why They're Not Enough)

A C struct just groups related data together:

```c
// A struct just holds data — no methods, no behavior
struct Point {
    int x;
    int y;
};

struct Point p;
p.x = 10;
p.y = 20;

// To "do things" with a Point, you write standalone functions:
double point_distance(struct Point *a, struct Point *b) {
    int dx = a->x - b->x;
    int dy = a->y - b->y;
    return sqrt(dx*dx + dy*dy);
}

// No inheritance — if you want a 3D point, you start from scratch:
struct Point3D {
    int x;
    int y;
    int z;
};
// And you'd need to rewrite every function for Point3D.
```

Compare to what you'd want:

```python
# What we WANT (but C can't do this natively):
class Point:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def distance(self, other):
        return sqrt((self.x - other.x)**2 + (self.y - other.y)**2)

class Point3D(Point):    # ← inheritance: reuse everything from Point
    def __init__(self, x, y, z):
        super().__init__(x, y)
        self.z = z
```

### The Solution: Build an Object System in C

Rather than switching to C++ (which has its own problems and wasn't well-suited
for cross-language bindings in the 1990s), the GNOME project built an **object
system on top of C**. This became **GObject**.


---

## Part 3: GLib — The "Standard Library" GNOME Wished C Had

Before we get to GObject, we need GLib. GLib is the foundational library that
everything else in GNOME builds on.

**Library file:** `/usr/lib/x86_64-linux-gnu/libglib-2.0.so.0.7200.4`
**Version on your system:** 2.72.4

C's standard library (`libc`) is deliberately minimal. It gives you `malloc`,
`printf`, `fopen`, and not much else. GLib fills the gaps:

### What GLib Provides

**Data structures** (C has none built-in):
```c
GList       *list;     // Doubly-linked list
GSList      *slist;    // Singly-linked list
GHashTable  *hash;     // Hash map (dictionary)
GArray      *array;    // Dynamic array (like Python list, JS array)
GQueue      *queue;    // Double-ended queue
GTree       *tree;     // Balanced binary tree
GString     *string;   // Growable string buffer
GBytes      *bytes;    // Immutable byte array
```

**Main Loop** (event loop):
```c
// GLib provides an event loop — the same concept as JavaScript's event loop
// or Python's asyncio. It waits for events and dispatches callbacks.
GMainLoop *loop = g_main_loop_new(NULL, FALSE);

// Add a timeout (like setTimeout in JS)
g_timeout_add_seconds(5, my_callback, user_data);

// Add an I/O watch (call me when this file descriptor has data)
g_io_add_watch(channel, G_IO_IN, on_data_available, user_data);

// Run forever, processing events
g_main_loop_run(loop);  // blocks here, dispatching callbacks
```

This main loop is critical — it's what GNOME Shell, GTK apps, and D-Bus all
use to process events. When you see `GLib.MainLoop()` in Python or JavaScript,
it's this exact C code underneath.

**String utilities:**
```c
gchar *upper = g_utf8_strup("hello", -1);     // → "HELLO" (UTF-8 aware!)
gchar *joined = g_strjoinv(", ", string_array); // → "a, b, c"
gchar **parts = g_strsplit("a:b:c", ":", -1);   // → ["a", "b", "c"]
```

**Memory management:**
```c
gpointer data = g_malloc(100);      // like malloc, but aborts on failure
g_free(data);                        // like free
gchar *copy = g_strdup("hello");     // duplicate a string (allocates memory)
```

**Error handling:**
```c
// C has no exceptions. GLib uses GError — an error object passed by pointer.
GError *error = NULL;
gchar *contents = NULL;

g_file_get_contents("/etc/hostname", &contents, NULL, &error);
if (error != NULL) {
    g_printerr("Failed: %s\n", error->message);
    g_error_free(error);
} else {
    g_print("Hostname: %s\n", contents);
    g_free(contents);
}
```

### The GLib Type System Foundation

GLib also provides `GType` — the foundation that GObject builds on. `GType` is
a runtime type registration system. Every type (integer, string, object, enum)
gets a unique integer ID:

```c
GType type_id = G_TYPE_STRING;   // a registered type for strings
GType type_id = G_TYPE_INT;      // a registered type for integers
GType type_id = GTK_TYPE_BUTTON; // a registered type for GtkButton (added by GTK)
```

This type registry is what allows D-Bus to serialize any value, GObject Introspection
to describe any API, and language bindings to convert between C types and native types.


---

## Part 4: GObject — An Object System Written in C

**Library file:** `/usr/lib/x86_64-linux-gnu/libgobject-2.0.so.0.7200.4`

GObject is built on top of GLib. It adds everything C lacks for object-oriented
programming:

| Feature | C (without GObject) | C (with GObject) |
|---|---|---|
| Classes | No | Yes (via macros and registration) |
| Inheritance | No | Yes (single inheritance) |
| Interfaces | No | Yes (like Java interfaces) |
| Properties | No | Yes (named, typed, observable) |
| Signals | No | Yes (event system with callbacks) |
| Runtime type info | No | Yes (you can ask "what type is this?") |
| Memory management | Manual malloc/free | Reference counting |

### How a GObject "Class" Looks in C

This is verbose. That's the price of building OOP in a language that doesn't
have it. But understanding this helps you understand why GJS does what it does.

Here's a minimal GObject class — a "Greeter" that has a `name` property and
a `greet` signal:

**Header file (greeter.h):**

```c
#pragma once
#include <glib-object.h>

// ═══════════════════════════════════════════════════
// BOILERPLATE MACROS
// ═══════════════════════════════════════════════════
// These macros define type-checking and casting functions.
// Every GObject class needs them. They look scary but they're
// just template code that GObject requires.

// MY_TYPE_GREETER expands to the GType ID for this class
#define MY_TYPE_GREETER (my_greeter_get_type())

// MY_GREETER(obj) casts a generic GObject pointer to MyGreeter*
// with runtime type checking (crashes if obj is not a MyGreeter)
#define MY_GREETER(obj) (G_TYPE_CHECK_INSTANCE_CAST((obj), MY_TYPE_GREETER, MyGreeter))

// MY_IS_GREETER(obj) returns TRUE if obj is a MyGreeter (or subclass)
#define MY_IS_GREETER(obj) (G_TYPE_CHECK_INSTANCE_TYPE((obj), MY_TYPE_GREETER))


// ═══════════════════════════════════════════════════
// THE CLASS STRUCTURES
// ═══════════════════════════════════════════════════
// GObject requires TWO structs for every class:

// 1. Instance struct — one per object you create
//    Contains the per-object data (like instance variables in Python/JS)
typedef struct _MyGreeter {
    GObject parent_instance;    // ← MUST be first field. This is "extends GObject"
    gchar *name;                // ← our custom field
} MyGreeter;

// 2. Class struct — one per class, shared by all instances
//    Contains virtual method pointers (like a vtable in C++)
typedef struct _MyGreeterClass {
    GObjectClass parent_class;  // ← MUST be first field. Inherits GObject's class data.
} MyGreeterClass;


// ═══════════════════════════════════════════════════
// PUBLIC API
// ═══════════════════════════════════════════════════

// This function registers the type with GObject. Called once, lazily.
GType       my_greeter_get_type (void);

// Constructor — naming convention: classname_new()
MyGreeter*  my_greeter_new      (const gchar *name);

// Method — naming convention: classname_methodname()
void        my_greeter_say_hello(MyGreeter *self);
```

**Implementation file (greeter.c):**

```c
#include "greeter.h"

// ═══════════════════════════════════════════════════
// SIGNAL IDS
// ═══════════════════════════════════════════════════
// Signals are identified by integer IDs at runtime.
enum {
    SIGNAL_GREETED,  // our custom signal
    N_SIGNALS        // total number of signals (a common C pattern)
};
static guint signals[N_SIGNALS] = { 0 };

// ═══════════════════════════════════════════════════
// PROPERTY IDS
// ═══════════════════════════════════════════════════
enum {
    PROP_0,          // unused (GObject convention: 0 is reserved)
    PROP_NAME,       // our "name" property
    N_PROPERTIES
};
static GParamSpec *properties[N_PROPERTIES] = { NULL };


// ═══════════════════════════════════════════════════
// TYPE REGISTRATION
// ═══════════════════════════════════════════════════
// This macro does ALL the registration boilerplate.
// It generates my_greeter_get_type() which registers MyGreeter
// as a subclass of G_TYPE_OBJECT with the GObject type system.
G_DEFINE_TYPE(MyGreeter, my_greeter, G_TYPE_OBJECT)
//             ↑          ↑           ↑
//             TypeName   prefix      parent type


// ═══════════════════════════════════════════════════
// PROPERTY GET/SET
// ═══════════════════════════════════════════════════
// GObject properties are NOT just struct fields you read directly.
// They go through get/set functions so that:
//   - The object can validate the value
//   - The object can emit "notify" signals when properties change
//   - Language bindings can access them generically

static void
my_greeter_set_property(GObject *object, guint prop_id,
                        const GValue *value, GParamSpec *pspec) {
    MyGreeter *self = MY_GREETER(object);
    switch (prop_id) {
    case PROP_NAME:
        g_free(self->name);                     // free old value
        self->name = g_value_dup_string(value);  // copy new value
        break;
    default:
        G_OBJECT_WARN_INVALID_PROPERTY_ID(object, prop_id, pspec);
    }
}

static void
my_greeter_get_property(GObject *object, guint prop_id,
                        GValue *value, GParamSpec *pspec) {
    MyGreeter *self = MY_GREETER(object);
    switch (prop_id) {
    case PROP_NAME:
        g_value_set_string(value, self->name);
        break;
    default:
        G_OBJECT_WARN_INVALID_PROPERTY_ID(object, prop_id, pspec);
    }
}


// ═══════════════════════════════════════════════════
// DESTRUCTOR
// ═══════════════════════════════════════════════════
// Called when the object's reference count drops to 0.
// Free any memory you allocated.
static void
my_greeter_finalize(GObject *object) {
    MyGreeter *self = MY_GREETER(object);
    g_free(self->name);  // free the string we allocated

    // MUST chain up to parent's finalize (like calling super() in a destructor)
    G_OBJECT_CLASS(my_greeter_parent_class)->finalize(object);
}


// ═══════════════════════════════════════════════════
// CLASS INIT — runs ONCE when the first instance is created
// ═══════════════════════════════════════════════════
// This sets up the class: registers properties, signals,
// and overrides virtual methods.
static void
my_greeter_class_init(MyGreeterClass *klass) {
    GObjectClass *object_class = G_OBJECT_CLASS(klass);

    // Override GObject virtual methods
    object_class->set_property = my_greeter_set_property;
    object_class->get_property = my_greeter_get_property;
    object_class->finalize = my_greeter_finalize;

    // Register the "name" property
    properties[PROP_NAME] = g_param_spec_string(
        "name",                  // property name (used in code)
        "Name",                  // human-readable name
        "The name to greet",     // description
        "World",                 // default value
        G_PARAM_READWRITE        // readable and writable
    );
    g_object_class_install_properties(object_class, N_PROPERTIES, properties);

    // Register the "greeted" signal
    signals[SIGNAL_GREETED] = g_signal_new(
        "greeted",                         // signal name
        G_TYPE_FROM_CLASS(klass),          // which type emits it
        G_SIGNAL_RUN_LAST,                 // when handlers run
        0,                                 // class offset (0 = no default handler)
        NULL, NULL,                        // accumulator (not needed)
        NULL,                              // marshaller (auto-detect)
        G_TYPE_NONE,                       // return type (void)
        1,                                 // number of parameters
        G_TYPE_STRING                      // parameter type (the greeting string)
    );
}


// ═══════════════════════════════════════════════════
// INSTANCE INIT — runs for EACH new object
// ═══════════════════════════════════════════════════
static void
my_greeter_init(MyGreeter *self) {
    // Set default values for instance fields
    self->name = g_strdup("World");
}


// ═══════════════════════════════════════════════════
// PUBLIC METHODS
// ═══════════════════════════════════════════════════

MyGreeter*
my_greeter_new(const gchar *name) {
    // g_object_new is THE way to create GObject instances.
    // It allocates memory, calls class_init (if first time),
    // calls instance_init, and sets properties.
    return g_object_new(MY_TYPE_GREETER,
                        "name", name,    // set the "name" property
                        NULL);           // NULL-terminated property list
}

void
my_greeter_say_hello(MyGreeter *self) {
    g_return_if_fail(MY_IS_GREETER(self));  // runtime type check

    gchar *greeting = g_strdup_printf("Hello, %s!", self->name);
    g_print("%s\n", greeting);

    // Emit the "greeted" signal — anyone connected to it will be called
    g_signal_emit(self, signals[SIGNAL_GREETED], 0, greeting);

    g_free(greeting);
}
```

**Using it:**

```c
// Create a greeter
MyGreeter *greeter = my_greeter_new("Alice");

// Connect to the "greeted" signal
g_signal_connect(greeter, "greeted", G_CALLBACK(on_greeted), NULL);

// Call a method
my_greeter_say_hello(greeter);  // prints "Hello, Alice!" and emits signal

// Change a property
g_object_set(greeter, "name", "Bob", NULL);

// Done — decrease reference count. When it hits 0, finalize() runs.
g_object_unref(greeter);
```

### That's a LOT of Code for a Simple Class

Yes. In Python this entire class is ~10 lines. In C with GObject, it's ~150 lines.
That's the cost. But the benefit is enormous:

1. **Any language** can create and use MyGreeter (Python, JS, Rust, Vala) because
   GObject has a standard memory layout and API
2. **Signals** work uniformly across all GObject classes
3. **Properties** can be enumerated, serialized, and bound
4. **Type safety** at runtime prevents crashes from wrong casts
5. **Reference counting** prevents memory leaks and use-after-free

### Reference Counting

GObject uses reference counting for memory management (not garbage collection):

```
MyGreeter *g = my_greeter_new("Alice");   // ref count = 1
g_object_ref(g);                           // ref count = 2
g_object_unref(g);                         // ref count = 1
g_object_unref(g);                         // ref count = 0 → finalize() → freed
```

Every time you store a reference to an object, you call `g_object_ref()`.
When you're done with it, you call `g_object_unref()`. When the count hits
zero, the object is destroyed.

This is deterministic (unlike garbage collection) — you know exactly when
destruction happens. But it's easy to mess up (forget to unref = memory leak;
unref too many times = crash).

### GObject Inheritance in Memory

The "first field must be the parent struct" rule creates a clever memory layout.
Every GObject instance starts with the same bytes as its parent:

```
Memory layout of a MyGreeter instance:

Offset  Field
──────  ─────
0x00    ┌─────────────────────┐
        │ GObject             │  ← parent (ref_count, type info, etc.)
        │   GTypeInstance     │
        │   ref_count         │
        │   qdata             │
0x18    ├─────────────────────┤
        │ name (gchar*)       │  ← our custom field
0x20    └─────────────────────┘
```

Because `GObject` is at offset 0, a `MyGreeter*` pointer is ALSO a valid
`GObject*` pointer — they point to the same address. This is how "inheritance"
works: any function that takes `GObject*` can receive `MyGreeter*` because
the memory starts the same way.

```c
MyGreeter *greeter = my_greeter_new("Alice");
GObject   *obj = (GObject*)greeter;  // valid! same pointer, same starting bytes
g_object_unref(obj);                  // works! GObject functions work on any subclass
```

### GObject Signals — The Event System

Signals are GObject's event system. Any GObject can emit signals, and any code
can connect callbacks to them:

```c
// EMITTER side: define and emit a signal
g_signal_emit(self, signals[SIGNAL_GREETED], 0, greeting_string);

// LISTENER side: connect a callback to the signal
gulong handler_id = g_signal_connect(greeter, "greeted", G_CALLBACK(on_greeted), user_data);

// The callback signature must match the signal's parameter types:
void on_greeted(MyGreeter *emitter, const gchar *greeting, gpointer user_data) {
    g_print("Received greeting: %s\n", greeting);
}

// Disconnect when done:
g_signal_handler_disconnect(greeter, handler_id);
```

This is the same system used by:
- GTK: `g_signal_connect(button, "clicked", G_CALLBACK(on_click), data)`
- Clutter: `clutter_actor_connect(actor, "button-press-event", ...)`
- Your GNOME extension: `this.connect('button-press-event', callback)` (in JS)

The signal name strings ("clicked", "greeted", "button-press-event") are registered
in `class_init` and looked up at runtime by the signal system.


---

## Part 5: GIO — I/O, D-Bus, Settings, and Applications

**Library file:** `/usr/lib/x86_64-linux-gnu/libgio-2.0.so.0.7200.4`

GIO is the third piece of the GLib/GObject/GIO trio. It provides high-level
I/O abstractions:

| Component | What It Does |
|---|---|
| GFile | File operations (read, write, copy, delete, monitor for changes) |
| GDBusConnection | D-Bus client and server support |
| GSettings | Application settings (backed by dconf, like Windows Registry) |
| GApplication | Application lifecycle (single instance, command line, activate) |
| GInputStream/GOutputStream | Stream-based I/O |
| GNetworkMonitor | Network connectivity monitoring |
| GNotification | Desktop notifications |
| GAction | Action framework (menu items, keyboard shortcuts) |
| GResource | Bundled application resources (icons, UI files, CSS) |
| GTask | Asynchronous task framework |

GIO is what makes D-Bus, file I/O, and settings work in GNOME Shell extensions
and GTK applications.


---

## Part 6: The GNOME Library Tower

Here's how all the libraries stack on top of each other:

```
┌────────────────────────────────────────────────────────────┐
│                    YOUR EXTENSION (JS)                     │
│            extension.js runs inside GNOME Shell            │
└──────────────────────────┬─────────────────────────────────┘
                           │ uses
┌──────────────────────────▼─────────────────────────────────┐
│                     GNOME Shell (JS + C)                   │
│  /usr/lib/gnome-shell/libgnome-shell.so (2.6 MB)          │
│  /usr/share/gnome-shell/js/ui/main.js (Shell UI logic)    │
│                                                            │
│  The desktop environment. Written mostly in JavaScript.    │
│  Panel, overview, app launcher, notifications, lock screen.│
└───┬─────────────────────────┬──────────────────────────────┘
    │ uses                    │ uses
┌───▼───────────────┐   ┌────▼─────────────────────────────┐
│ St (Shell Toolkit)│   │ Mutter (Compositor + WM)         │
│ /usr/lib/gnome-   │   │ /usr/lib/x86_64-linux-gnu/       │
│  shell/libst-1.0  │   │  libmutter-10.so.0               │
│  .so (551 KB)     │   │                                   │
│                   │   │ Manages windows, workspaces,      │
│ Widgets for the   │   │ input, GPU rendering, displays.   │
│ Shell: St.Label,  │   │ IS the Wayland compositor.        │
│ St.Button, St.Box │   │                                   │
│ St.Icon, etc.     │   │ Contains its own Clutter fork:    │
│                   │   │  libmutter-clutter-10.so          │
│ Built on Clutter  │   │  libmutter-cogl-10.so (GPU)      │
│ (scene graph)     │   │  libmutter-cogl-pango-10.so      │
└───┬───────────────┘   └────┬──────────────────────────────┘
    │ built on               │ built on
    └───────┬────────────────┘
            │
┌───────────▼────────────────────────────────────────────────┐
│              Clutter (Scene Graph & Animation)             │
│  /usr/lib/x86_64-linux-gnu/libclutter-1.0.so.0            │
│                                                            │
│  Everything on screen is a "Clutter Actor" positioned in   │
│  a 2D scene graph. Actors can be animated, transformed,    │
│  and receive input events.                                 │
│                                                            │
│  ClutterActor → ClutterContainer → StWidget → StLabel     │
│  (base)         (can hold children)  (styled)   (text)     │
└───────────────────────────┬────────────────────────────────┘
                            │ built on
┌───────────────────────────▼────────────────────────────────┐
│                 GObject + GLib + GIO                        │
│                                                            │
│  libgobject-2.0.so  (object system, signals, properties)   │
│  libglib-2.0.so     (data structures, main loop, strings)  │
│  libgio-2.0.so      (files, D-Bus, settings, networking)   │
│                                                            │
│  THE FOUNDATION. Everything above depends on these three.  │
└───────────────────────────┬────────────────────────────────┘
                            │ built on
┌───────────────────────────▼────────────────────────────────┐
│                  Linux Kernel + libc                        │
│                                                            │
│  System calls, memory management, process management,      │
│  device drivers, file systems.                             │
└────────────────────────────────────────────────────────────┘
```

### The Inheritance Chain of an St.Label

When you write `new St.Label({text: 'Hello'})` in your extension, the object
you get has a deep inheritance chain:

```
GObject                     ← reference counting, signals, properties
  └── GInitiallyUnowned     ← variant of GObject for "floating" references
        └── ClutterActor    ← position, size, visibility, animation, events
              └── StWidget  ← CSS styling, pseudo-classes, accessibility
                    └── StLabel  ← text content, text alignment
```

Each level adds capabilities:
- As a **GObject**: it has signals you can connect to, properties you can set
- As a **ClutterActor**: it has a position, size, opacity, and can be animated
- As an **StWidget**: it can be styled with CSS (`style_class`, inline `style`)
- As an **StLabel**: it can display text

This is the power of GObject's inheritance — one `St.Label` instance benefits
from code spread across four different libraries.


---

## Part 7: GObject Introspection — The Rosetta Stone

This is the key technology that makes everything work across languages.

### The Problem

GLib, GObject, Clutter, St — they're all written in **C**. If you want to use
them from Python, JavaScript, Lua, Rust, or Vala, someone needs to write
**bindings** — code that translates between the language and C.

In the old days (pre-2005), bindings were written **by hand**. PyGTK was a
hand-written Python binding for GTK. Every time GTK added a new function,
someone had to manually write the Python wrapper. This didn't scale — there
were hundreds of functions and dozens of languages.

### The Solution: Machine-Readable API Descriptions

**GObject Introspection (GI)** solves this by having each C library ship a
**machine-readable description** of its entire API. This description contains
every class, method, signal, property, enum, and type. Then, any language
runtime can read this description and auto-generate bindings.

```
OLD WAY (per-language, manual):

  C Library ──→ Hand-written Python bindings
  C Library ──→ Hand-written JavaScript bindings
  C Library ──→ Hand-written Lua bindings
  C Library ──→ Hand-written Ruby bindings
  (100 libraries × 5 languages = 500 binding packages to maintain)


NEW WAY (GObject Introspection):

  C Library ──→ .gir file (XML) ──→ .typelib file (binary)
                                          ↓
                            ┌─────────────┼──────────────┐
                            ↓             ↓              ↓
                         Python         GJS (JS)       Lua
                      (PyGObject)     (imports.gi)   (lgi)

  (100 libraries × 1 description = 100 files. ALL languages read them.)
```

### The Two File Formats

**`.gir` files** — XML, human-readable, used at build time:

Your system has these:
```
/usr/share/gnome-shell/gir-1.0/Shell-0.1.gir   (248 KB)
/usr/share/gnome-shell/gir-1.0/St-1.0.gir      (444 KB)
/usr/share/gnome-shell/gir-1.0/Gvc-1.0.gir     (150 KB)
```

A `.gir` file looks like this (simplified example):

```xml
<?xml version="1.0"?>
<repository xmlns="http://www.gtk.org/introspection/core/1.0">
  <namespace name="St" version="1.0"
             shared-library="libst-1.0.so">

    <class name="Label"
           parent="Widget"
           glib:type-name="StLabel"
           glib:get-type="st_label_get_type">

      <constructor name="new" c:identifier="st_label_new">
        <return-value transfer-ownership="none">
          <type name="Widget" c:type="StWidget*"/>
        </return-value>
        <parameters>
          <parameter name="text" transfer-ownership="none">
            <type name="utf8" c:type="const gchar*"/>
          </parameter>
        </parameters>
      </constructor>

      <property name="text" writable="1" transfer-ownership="none">
        <type name="utf8" c:type="gchar*"/>
      </property>

      <glib:signal name="clicked">
        <!-- signal parameters would go here -->
      </glib:signal>

    </class>
  </namespace>
</repository>
```

This XML tells any language:
- There's a class called `Label` in namespace `St`
- It extends `Widget`
- It has a constructor `st_label_new` that takes a `const gchar*` (UTF-8 string)
- It has a writable property called `text` of type string
- It has a signal called `clicked`
- The actual C code is in `libst-1.0.so`

**`.typelib` files** — binary, compact, used at runtime:

Your system has **107** of these:
```
/usr/lib/x86_64-linux-gnu/girepository-1.0/GLib-2.0.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/GObject-2.0.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/Gio-2.0.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/Gtk-3.0.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/Gtk-4.0.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/Gdk-3.0.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/Clutter-1.0.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/Soup-2.4.typelib
/usr/lib/x86_64-linux-gnu/girepository-1.0/WebKit2-4.0.typelib
... and 98 more
```

These are compiled from `.gir` files using `g-ir-compiler`. They're memory-mapped
at runtime for fast lookups.

### How a `.typelib` Gets Created

The flow from C source to runtime binding:

```
Step 1: Write C code with GObject conventions
─────────────────────────────────────────────
  st-label.h  (header — declares StLabel class, methods, properties)
  st-label.c  (implementation — the actual code)

Step 2: Compile the C code into a shared library
─────────────────────────────────────────────────
  gcc -shared -o libst-1.0.so st-label.c ...
  Result: /usr/lib/gnome-shell/libst-1.0.so  (machine code)

Step 3: Scan the source to generate .gir (XML description)
──────────────────────────────────────────────────────────
  g-ir-scanner --library=st-1.0 st-label.h st-label.c ... -o St-1.0.gir

  The scanner reads the C headers AND the compiled library.
  It understands GObject conventions (g_object_class_install_properties,
  g_signal_new, etc.) and extracts the full API description.

  Special comments in the C code (called "annotations") help:

    /**
     * st_label_new:
     * @text: (nullable): the text to display
     *
     * Returns: (transfer none): a new #StLabel
     */

  "(nullable)" and "(transfer none)" are GI annotations that tell
  the scanner about ownership, nullability, and other metadata that
  C's type system can't express.

Step 4: Compile .gir to .typelib (binary)
─────────────────────────────────────────
  g-ir-compiler St-1.0.gir -o St-1.0.typelib
  Result: compact binary format for fast runtime loading

Step 5: At runtime, language bindings read the .typelib
──────────────────────────────────────────────────────
  Python:      from gi.repository import St
  JavaScript:  const St = imports.gi.St;

  Both load St-1.0.typelib, discover all classes/methods/signals,
  and create language-native wrappers on the fly.
```


---

## Part 8: GJS — JavaScript Meets C

**Binary:** `/usr/bin/gjs` (→ `/usr/bin/gjs-console`)
**Version on your system:** GJS 1.72.4
**Library:** `/usr/lib/x86_64-linux-gnu/libgjs.so.0`
**JS Engine:** SpiderMonkey 91.10.0 (`/usr/lib/x86_64-linux-gnu/libmozjs-91.so.0`, 12 MB)

### What is GJS?

GJS is a JavaScript runtime that combines:
1. **SpiderMonkey** — Mozilla's JavaScript engine (the same engine that runs JS in Firefox)
2. **GObject Introspection bindings** — auto-generated wrappers for C libraries
3. **Custom integration code** — that bridges JS objects and GObject instances

GJS is NOT:
- Node.js (no npm, no require(), no V8 engine)
- A browser (no DOM, no window object, no fetch)
- Deno or Bun

GJS is specifically built for one purpose: running JavaScript that uses GNOME's
C libraries.

### How `imports.gi.St` Works — Step by Step

When your extension code runs `const St = imports.gi.St;`, here's what happens:

```
Your JS code:  const St = imports.gi.St;
                              │
                              ▼
Step 1: GJS sees "imports.gi" — this is the GI namespace
        ─────────────────────────────────────────────
        "gi" is a special importer built into GJS. It knows
        how to load GObject Introspection typelibs.

                              │
                              ▼
Step 2: GJS looks for "St" in the typelib search path
        ─────────────────────────────────────────────
        It searches for St-1.0.typelib (or St-<version>.typelib) in:
          /usr/lib/x86_64-linux-gnu/girepository-1.0/
          /usr/lib/gnome-shell/girepository-1.0/  ← found here!

                              │
                              ▼
Step 3: GJS memory-maps the typelib
        ──────────────────────
        The typelib is loaded into memory. It's a compact binary
        format that can be read without parsing (like a database).

                              │
                              ▼
Step 4: GJS loads the shared library
        ────────────────────────────
        The typelib says the C code is in "libst-1.0.so".
        GJS calls dlopen("/usr/lib/gnome-shell/libst-1.0.so")
        to load the C library into the process.

                              │
                              ▼
Step 5: GJS creates a JavaScript namespace object
        ──────────────────────────────────────────
        GJS creates a JS object and populates it with properties
        for every class, function, enum, and constant in the typelib.

        St = {
            Label: [Function: constructor for StLabel],
            Button: [Function: constructor for StButton],
            BoxLayout: [Function: constructor for StBoxLayout],
            Icon: [Function: constructor for StIcon],
            Align: { START: 0, MIDDLE: 1, END: 2 },
            ...
        }

        These are NOT pre-created. They're created LAZILY — St.Label
        is only set up when you first access it.

                              │
                              ▼
Step 6: Your code uses St.Label
        ────────────────────────
        const St = imports.gi.St;  // steps 1-5 happened
        let label = new St.Label({ text: 'Hello' });
        //          ↑
        //          This triggers step 7...

                              │
                              ▼
Step 7: GJS creates a GObject instance
        ────────────────────────────────
        "new St.Label({text: 'Hello'})" becomes:

        a) GJS reads the typelib to find StLabel's constructor
        b) GJS calls g_object_new(ST_TYPE_LABEL, "text", "Hello", NULL)
           — this is the C function that creates GObject instances
        c) The C code allocates memory, initializes the StLabel
        d) GJS creates a JavaScript "wrapper" object
        e) The JS wrapper and C object are linked:

           ┌──────────────────┐     ┌──────────────────┐
           │ JS wrapper object│ ←──→│ C StLabel object  │
           │                  │     │                   │
           │ .text            │     │ text = "Hello"    │
           │ .add_child()     │     │ st_label_new()    │
           │ .connect()       │     │ g_signal_connect()│
           └──────────────────┘     └──────────────────┘

        When you access label.text in JS, GJS:
          1. Sees "text" is a GObject property (from the typelib)
          2. Calls g_object_get(c_object, "text", &value, NULL)
          3. Converts the C string to a JS string
          4. Returns it to your JS code
```

### How Method Calls Cross the JS↔C Boundary

```javascript
label.add_child(icon);
```

```
JS world                         C world
────────                         ───────

label.add_child(icon)
    │
    ▼
GJS looks up "add_child" in the typelib
    → found: clutter_actor_add_child(ClutterActor*, ClutterActor*)
    → first param is ClutterActor* (label's C object)
    → second param is ClutterActor* (icon's C object)
    │
    ▼
GJS unwraps the JS objects to get C pointers
    → label  JS wrapper → C pointer 0x55a3b7c04a80
    → icon   JS wrapper → C pointer 0x55a3b7c05120
    │
    ▼
GJS calls the C function via libffi
    → clutter_actor_add_child(0x55a3b7c04a80, 0x55a3b7c05120)
    │
    ▼
C code executes (in libmutter-clutter-10.so)
    → adds icon to label's child list
    → queues a redraw
    → emits "actor-added" signal
    │
    ▼
Control returns to JS
```

**libffi** (Foreign Function Interface) is the library that makes the actual
C function call. GJS knows the function signature from the typelib (what
arguments it takes, what it returns) and uses libffi to construct the call
at runtime. `/usr/lib/x86_64-linux-gnu/libffi.so.8` on your system.

### Memory: Two Worlds Colliding

GJS has to manage two memory systems simultaneously:

```
JavaScript world:               C world:
  Garbage collection              Reference counting
  (SpiderMonkey GC)               (g_object_ref / g_object_unref)

  JS objects are freed            C objects are freed when
  when no JS code can             ref count hits 0
  reach them anymore
```

GJS bridges these:

1. When a C object is wrapped in JS, GJS calls `g_object_ref()` (increases
   ref count) so the C object won't be freed while JS holds a reference.

2. When the JS garbage collector collects the wrapper, GJS calls
   `g_object_unref()` (decreases ref count). If no other C code holds a
   reference, the C object is freed too.

3. `destroy()` is special — it explicitly tears down a C object (removes it
   from the scene graph, disconnects signals). The JS wrapper becomes "dead" —
   accessing properties on it will throw. This is why you see:
   ```javascript
   this._indicator.destroy();    // C object torn down
   this._indicator = null;       // drop JS reference → GC can collect wrapper
   ```


---

## Part 9: How GNOME Shell Starts

Now we can trace the complete journey from boot to your extension running:

```
1. SYSTEM BOOT
   ────────────
   Linux kernel starts → systemd starts → display manager (GDM) starts

   GDM shows the login screen. You enter your password.

2. SESSION START
   ─────────────
   GDM starts a user session. The session runs gnome-shell:

   /usr/bin/gnome-shell

   This single binary IS:
   - The Wayland compositor (via Mutter/libmutter)
   - The window manager
   - The desktop UI (panel, overview, app launcher)
   - The JavaScript runtime (via GJS/libgjs)

3. GNOME SHELL INITIALIZATION
   ──────────────────────────
   gnome-shell starts up:

   a) Mutter initializes:
      - Connects to the GPU (via DRM/KMS kernel interface)
      - Sets up display outputs (monitors)
      - Creates the Wayland socket (/run/user/1000/wayland-0)
      - Starts the Clutter scene graph

   b) GJS runtime initializes:
      - SpiderMonkey JS engine starts
      - GI typelib search paths are configured

   c) GNOME Shell loads its JavaScript:
      - /usr/share/gnome-shell/js/ui/main.js is loaded
      - main.js creates the Panel, Overview, LookingGlass, etc.
      - All the JS code in /usr/share/gnome-shell/js/ui/*.js runs

   d) The main loop starts:
      - GLib.MainLoop begins running
      - Wayland clients can now connect
      - Input events are processed
      - Frames are rendered to the screen

4. EXTENSION LOADING
   ─────────────────
   During step 3c, the Extension Manager loads:

   a) Reads the list of enabled extensions from GSettings:
      gsettings get org.gnome.shell enabled-extensions
      → ['ubuntu-dock@ubuntu.com', 'helloworld@example.com', ...]

   b) For each enabled extension:
      - Finds directory: ~/.local/share/gnome-shell/extensions/helloworld@example.com/
      - Reads metadata.json
      - Checks shell-version matches current GNOME Shell version
      - Loads extension.js into the GJS runtime
      - Calls init() → gets back an object with enable()/disable()
      - Calls enable()

5. YOUR EXTENSION RUNS
   ────────────────────
   enable() executes inside the GNOME Shell process:

   this._indicator = new HelloButton();

   This call chain:
     JS: new HelloButton()
       → GJS: GObject.registerClass created this type earlier
       → GJS: calls g_object_new(HELLO_BUTTON_TYPE, ...)
       → C: PanelMenu.Button allocates memory, sets up actor
       → C: Clutter adds the actor to the scene graph
       → JS: _init() runs, creates St.Label, connects signals
       → JS: returns the wrapper object

   Main.panel.addToStatusArea('hello-world-indicator', this._indicator, 0, 'right');

   This call chain:
     JS: addToStatusArea(...)
       → JS: GNOME Shell's panel.js code runs
       → JS: adds the actor to the panel's right box
       → GJS → C: clutter_actor_add_child(panel_right_box, indicator)
       → C: Clutter scene graph is updated
       → C: Mutter marks the panel region for redraw
       → C: Next frame, Mutter composites the updated panel to the screen
       → Your "Hello" button appears on screen

6. USER CLICKS THE BUTTON
   ───────────────────────
   a) User clicks → hardware interrupt → kernel → Mutter input handler
   b) Mutter determines which Clutter actor is at the click coordinates
   c) Mutter delivers a ClutterButtonEvent to the actor (HelloButton)
   d) Clutter emits the 'button-press-event' signal on the actor
   e) GJS intercepts the signal (it connected a JS callback earlier)
   f) GJS calls your JavaScript callback: () => { Main.notify(...) }
   g) Main.notify() creates a notification in the Shell UI
   h) The notification banner renders on screen
```


---

## Part 10: The Complete Technology Map

Here is every technology referenced in this article and how they relate:

```
┌──────────────────────────────────────────────────────────────────────┐
│                        YOUR EXTENSION CODE                          │
│                     (extension.js — JavaScript)                      │
│                                                                      │
│  const St = imports.gi.St;     ← loads St-1.0.typelib               │
│  new St.Label({text:'Hello'})  ← GJS creates C StLabel via GI       │
│  this.connect('clicked', ...)  ← GObject signal system               │
│  Main.panel.addToStatusArea()  ← Shell's own JS code                 │
└──────────────┬───────────────────────────────────────────────────────┘
               │
       ┌───────▼───────┐
       │    GJS 1.72    │  JavaScript runtime for GNOME
       │   /usr/bin/gjs │  Combines SpiderMonkey + GI bindings
       └───┬───────┬───┘
           │       │
    ┌──────▼──┐  ┌─▼──────────────────────┐
    │SpiderMon│  │ GObject Introspection   │
    │key 91.10│  │                         │
    │         │  │ libgirepository-1.0.so  │
    │ Mozilla │  │                         │
    │ JS      │  │ Reads 107 .typelib files│
    │ engine  │  │ to discover C APIs      │
    │         │  │ at runtime              │
    │ Parses  │  │                         │
    │ JS code │  │ Uses libffi to call     │
    │ JIT     │  │ C functions dynamically │
    │ compiles│  └──┬──────────────────────┘
    │ runs it │     │ reads typelibs for:
    └─────────┘     │
                    ├── St-1.0.typelib ──────→ libst-1.0.so (Shell widgets)
                    ├── Shell-0.1.typelib ───→ libgnome-shell.so (Shell internals)
                    ├── Clutter-1.0.typelib ─→ libmutter-clutter-10.so (scene graph)
                    ├── GObject-2.0.typelib ─→ libgobject-2.0.so (object system)
                    ├── GLib-2.0.typelib ────→ libglib-2.0.so (core utilities)
                    ├── Gio-2.0.typelib ─────→ libgio-2.0.so (I/O, D-Bus)
                    └── ... 101 more typelibs for other libraries

                    Each typelib is a binary description of a C library's API.
                    Each .so is the actual compiled C code.
                    GJS + GI connect them: JS code → typelib lookup → C call via libffi.
```

### Glossary

| Term | What It Is |
|---|---|
| **C** | Programming language. Low-level, fast, manual memory. All GNOME core libraries are written in C. |
| **Shared library (.so)** | Compiled C code in a file. Loaded into memory at runtime. Shared by multiple programs. |
| **Header file (.h)** | Text file declaring a library's API (function signatures, types). Used by the C compiler. |
| **Dynamic linking** | The OS connecting a program to .so files at runtime (done by ld-linux). |
| **GLib** | Core C utility library. Data structures, main loop, strings. The foundation everything builds on. |
| **GObject** | Object system built in C on top of GLib. Adds classes, inheritance, signals, properties, ref counting. |
| **GIO** | I/O library built on GObject. Files, D-Bus, settings, networking. |
| **GType** | GLib's runtime type registration system. Every type gets a unique integer ID. |
| **Reference counting** | Memory management: track how many pointers reference an object. Free when count hits 0. |
| **Signal** | GObject's event system. An object emits a signal; connected callbacks run. Like DOM events. |
| **Property** | A named, typed value on a GObject. Accessed via get/set functions. Observable (emits "notify" on change). |
| **Clutter** | Scene graph library. Every visible thing is an "actor" with position, size, opacity. Handles animation and input events. |
| **Scene graph** | A tree of visual objects. Parent-child relationships determine rendering order and coordinate systems. |
| **St (Shell Toolkit)** | Widget library built on Clutter, specifically for GNOME Shell. Adds CSS styling. |
| **Mutter** | GNOME's compositor and window manager. The Wayland display server. Manages windows, displays, input. |
| **Compositor** | Combines all window buffers into the final screen image. Adds effects (shadows, transparency). |
| **GNOME Shell** | The desktop environment UI. Panel, overview, launcher, notifications. Written in JS, runs inside Mutter. |
| **GJS** | JavaScript runtime. SpiderMonkey engine + GObject Introspection bindings. Runs GNOME Shell's JS code. |
| **SpiderMonkey** | Mozilla's JavaScript engine (same as Firefox). Parses, compiles (JIT), and runs JavaScript. |
| **GObject Introspection (GI)** | System for describing C library APIs in machine-readable format (.gir/.typelib). Enables auto-generated language bindings. |
| **.gir file** | XML description of a C library's API. Human-readable. Used at build time. |
| **.typelib file** | Binary (compiled) version of .gir. Compact. Memory-mapped at runtime for fast lookups. |
| **libffi** | Foreign Function Interface library. Lets code call C functions whose signatures are only known at runtime. |
| **g_object_new()** | THE function for creating GObject instances. Allocates memory, runs initializers, sets properties. |
| **GObject.registerClass()** | GJS function that registers a JavaScript class as a GObject type. Required for extending C classes from JS. |
| **_init()** | GObject constructor in GJS. NOT JavaScript's constructor(). Runs after C-side allocation is complete. |
| **imports.gi** | GJS's special importer that loads GI typelibs and creates JS wrappers for C libraries. |
| **Main loop** | An infinite loop that waits for events (input, timers, I/O, D-Bus messages) and dispatches callbacks. Core of all event-driven GNOME programs. |
| **D-Bus** | Inter-process communication system. Programs send messages through a bus daemon. Used for notifications, media control, settings, and more. |
| **destroy()** | Clutter method that removes an actor from the scene, disconnects signals, frees C resources. Different from JS garbage collection. |
