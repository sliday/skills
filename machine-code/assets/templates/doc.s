// TITLE: a macOS document app. One window, one UTF-8 text file: open, edit, undo, save, "save the changes?", files from Finder.
//   ./build.sh ; open TITLE.app                    run it (open TITLE.app FILE, or drop a file on the icon)
//   TITLE.app/Contents/MacOS/TITLE --copy IN OUT   no window: load IN, save as OUT, through the code that the menus use
//   TITLE.app/Contents/MacOS/TITLE --edit IN OUT   the same, with typing between: "typed", half an emoji, " after"
//   ./test.sh                                      hostile text and hostile folders, through --copy and --edit
// Rules it keeps. Keep them when you change it:
//   load   refuses what is not UTF-8. A lossy load followed by a save destroys the file.
//   text   CFStringGetBytes says how far it came. It stops at half a surrogate pair: put U+FFFD there and go on.
//   save   writes a new file beside the old one, all of it, syncs it, then renames. A failure at any step leaves the old file whole.
//   exit   nothing below calls exit once the window is up. Errors come back as a number, the shell shows them, the text stays.
.macro LA r, s
  adrp \r, \s@PAGE
  add  \r, \r, \s@PAGEOFF
.endm
.macro GOT r, s                     // an imported symbol. x30 must be saved here if you link with -delay_framework
  adrp \r, \s@GOTPAGE
  ldr  \r, [\r, \s@GOTPAGEOFF]
.endm
.macro ENTER                        // x19-x26, and 32 bytes of locals at sp
  sub sp, sp, #112
  stp x29, x30, [sp, #96]
  add x29, sp, #96
  stp x19, x20, [sp, #32]
  stp x21, x22, [sp, #48]
  stp x23, x24, [sp, #64]
  stp x25, x26, [sp, #80]
.endm
.macro LEAVE
  ldp x19, x20, [sp, #32]
  ldp x21, x22, [sp, #48]
  ldp x23, x24, [sp, #64]
  ldp x25, x26, [sp, #80]
  ldp x29, x30, [sp, #96]
  add sp, sp, #112
  ret
.endm
.macro CF name, text                // a constant NSString, ASCII only
.section __TEXT,__cstring,cstring_literals
L_\name: .asciz "\text"
.set LEN_\name, . - L_\name - 1
.section __DATA,__cfstring
.p2align 3
\name: .quad ___CFConstantStringClassReference, 0x7c8, L_\name, LEN_\name
.endm

.equ UTF8, 0x08000100
.equ PATHMAX, 1024
.equ G_VIEW, 0
.equ G_WIN, 8
.equ G_DIRTY, 16                    // 1 = the text differs from the file
.equ G_PATH, 24                     // C string, empty = no file yet
.equ G_TMP, 24 + PATHMAX
.equ G_DST, 24 + 2 * PATHMAX + 16
.equ G_SIZE, 24 + 3 * PATHMAX + 16
.equ E_UTF8, 1001                   // our own errors, above every errno
.equ E_KIND, 1002
.equ E_LONG, 1003

.text
.globl _main
.p2align 4
// ---------------------------------------------------------------- the file. No UI below this line
// load(x0 C path) -> w0 0 or error. The text and G_PATH change only when all went well.
load:
  ENTER
  mov x19, x0
  mov x20, #0                       // buffer
  mov x23, #0                       // error
  mov w1, #4                        // O_RDONLY | O_NONBLOCK: a pipe must not hold the app here
  bl  _open
  mov w21, w0
  tbnz w0, #31, 8f
  sub sp, sp, #144                  // struct stat
  mov x1, sp
  bl  _fstat
  ldrh w9, [sp, #4]                 // st_mode
  ldr x22, [sp, #96]                // st_size
  add sp, sp, #144
  tbnz w0, #31, 8f
  and w9, w9, #0xf000
  mov w23, #E_KIND
  cmp w9, #0x8000                   // a plain file, no folder and no pipe
  b.ne 9f
  mov w23, #E_LONG
  lsr x9, x22, #30
  cbnz x9, 9f
  mov w23, #0
  add x0, x22, #4                   // the text goes to +4, see the byte order mark below
  bl  _malloc
  mov x20, x0
  cbz x0, 8f
  mov x24, #0                       // bytes so far
1: subs x2, x22, x24
  b.eq 2f
  mov w0, w21
  add x1, x20, #4
  add x1, x1, x24
  bl  _read
  tbnz x0, #63, 7f
  cbz x0, 2f                        // the file got shorter
  add x24, x24, x0
  b   1b
7: bl ___error
  ldr w9, [x0]
  cmp w9, #4                        // EINTR
  b.eq 1b
  mov w23, w9
  b   9f
2: add x1, x20, #4
  mov x2, x24
  cmp x24, #3
  b.lo 3f
  ldrh w9, [x20, #4]                // CFStringCreateWithBytes eats one byte order mark, a save would lose it.
  ldrb w10, [x20, #6]               // So give it a second one
  orr w9, w9, w10, lsl #16
  movz w10, #0xbbef
  movk w10, #0xbf, lsl #16
  cmp w9, w10
  b.ne 3f
  lsl w10, w10, #8
  str w10, [x20]                    // bytes 1 to 3: the mark
  add x1, x20, #1
  add x2, x24, #3
3: mov x0, #0
  movz w3, #(UTF8 & 0xffff)
  movk w3, #(UTF8 >> 16), lsl #16
  mov w4, #0
  bl  _CFStringCreateWithBytes      // NULL when one byte is wrong
  mov w23, #E_UTF8
  cbz x0, 9f
  mov w23, #0
  mov x25, x0
  LA  x26, G
  mov x0, x19
  add x1, x26, #G_TMP
  bl  _realpath$DARWIN_EXTSN        // follow links: a save must replace the file, not the link
  cbz x0, 6f
  add x0, x26, #G_PATH
  add x1, x26, #G_TMP
  mov x2, #PATHMAX
  bl  _strlcpy
  ldr x0, [x26, #G_VIEW]
  mov x2, x25
  bl  "_objc_msgSend$setString:"
  ldr x0, [x26, #G_VIEW]
  bl  _objc_msgSend$undoManager
  bl  _objc_msgSend$removeAllActions
  str wzr, [x26, #G_DIRTY]
  mov x0, x25
  bl  _CFRelease
  b   9f
6: bl ___error
  ldr w23, [x0]
  mov x0, x25
  bl  _CFRelease
  b   9f
8: bl ___error
  ldr w23, [x0]
9: tbnz w21, #31, 5f
  mov w0, w21
  bl  _close
5: mov x0, x20
  bl  _free
  mov w0, w23
  LEAVE

// text() -> x0 malloc'd UTF-8 or 0, x1 length
text:
  ENTER
  LA  x9, G
  ldr x0, [x9, #G_VIEW]
  bl  _objc_msgSend$string
  mov x19, x0
  bl  _CFStringGetLength
  mov x20, x0                       // UTF-16 units
  add x0, x0, x0, lsl #1            // each gives at most 3 bytes
  add x21, x0, #1
  mov x0, x21
  bl  _malloc
  mov x22, x0
  mov x23, #0                       // units done
  mov x24, #0                       // bytes done
  cbz x0, 9f
1: subs x2, x20, x23
  b.eq 9f
  str xzr, [sp, #8]
  add x9, sp, #8
  str x9, [sp]                      // argument 9: bytes used
  mov x0, x19
  mov x1, x23
  movz w3, #(UTF8 & 0xffff)
  movk w3, #(UTF8 >> 16), lsl #16
  mov w4, #0                        // no loss byte: stop at what cannot be converted
  mov w5, #0
  add x6, x22, x24
  sub x7, x21, x24
  bl  _CFStringGetBytes
  add x23, x23, x0
  ldr x9, [sp, #8]
  add x24, x24, x9
  cmp x23, x20
  b.eq 9f
  add x9, x22, x24                  // half a surrogate pair: U+FFFD for it, then the rest
  mov w10, #0xbfef
  strh w10, [x9]
  mov w10, #0xbd
  strb w10, [x9, #2]
  add x24, x24, #3
  add x23, x23, #1
  b   1b
9: mov x0, x22
  mov x1, x24
  LEAVE

// save(x0 C path) -> w0 0 or errno. Takes G_PATH and clears G_DIRTY only when the new file is in place.
save:
  ENTER
  mov x19, x0
  LA  x26, G
  mov w21, #-1                      // file
  bl  text
  mov x20, x0
  mov x22, x1
  mov w23, #12                      // ENOMEM
  cbz x0, 9f
  mov x0, x19
  add x1, x26, #G_DST
  bl  _realpath$DARWIN_EXTSN        // a link: write the file that it names, keep the link
  cbnz x0, 1f
  mov x0, x19
  add x1, x26, #G_TMP
  mov x2, #PATHMAX
  bl  _readlink
  mov w23, #2                       // a link to nothing: say so, do not replace the link
  tbz x0, #63, 9f
  add x0, x26, #G_DST               // no such file yet
  mov x1, x19
  mov x2, #PATHMAX
  bl  _strlcpy
1: add x19, x26, #G_DST
  mov x0, x19
  mov w1, #0
  bl  _access                       // is there an old file
  mov w25, w0
  cbnz w0, 1f
  mov x0, x19
  mov w1, #2                        // W_OK: a rename would replace a read-only file without a word
  bl  _access
  tbnz w0, #31, 7f
1: add x0, x26, #G_TMP
  mov x1, x19
  mov x2, #(PATHMAX + 16)
  bl  _strlcpy
  add x0, x26, #G_TMP
  mov w1, #'/'
  bl  _strrchr                      // the folder, then a short name: old name + suffix can be too long
  add x9, x26, #G_TMP
  cmp x0, #0
  csinc x9, x9, x0, eq
  strb wzr, [x9]
  add x0, x26, #G_TMP
  LA  x1, t_x
  mov x2, #(PATHMAX + 16)
  bl  _strlcat
  add x0, x26, #G_TMP
  bl  _mkstemp                      // in the same folder: rename works only inside one volume
  mov w21, w0
  tbnz w0, #31, 7f
  cbnz w25, 2f
  mov x0, x19
  add x1, x26, #G_TMP
  mov x2, #0
  mov w3, #7                        // ACL, mode and owner, extended attributes of the old file
  bl  _copyfile
  tbnz w0, #31, 6f
  b   3f
2: mov w0, #0
  bl  _umask
  mov w24, w0
  bl  _umask                        // put it back: w0 still holds it
  mov w1, #0x1b6                    // 0666
  bic w1, w1, w24
  mov w0, w21
  bl  _fchmod
  tbnz w0, #31, 6f
3: mov x24, #0
4: subs x2, x22, x24
  b.eq 5f
  mov w0, w21
  add x1, x20, x24
  bl  _write
  tbnz x0, #63, 8f
  add x24, x24, x0                  // often all of it, never promised
  b   4b
8: bl ___error
  ldr w9, [x0]
  cmp w9, #4
  b.eq 4b
  b   6f
5: mov w0, w21
  bl  _fsync
  tbnz w0, #31, 6f
  add x0, x26, #G_TMP
  mov x1, x19
  bl  _rename
  tbnz w0, #31, 6f
  add x0, x26, #G_PATH
  mov x1, x19
  mov x2, #PATHMAX
  bl  _strlcpy
  str wzr, [x26, #G_DIRTY]
  mov w23, #0
  b   9f
6: bl ___error                      // read errno before unlink writes its own
  ldr w23, [x0]
  mov w0, #0
  bl  _acl_init
  mov x24, x0
  mov x2, x0
  add x0, x26, #G_TMP
  mov w1, #0x100                    // ACL_TYPE_EXTENDED: the copied list may forbid the delete
  bl  _acl_set_file
  mov x0, x24
  bl  _acl_free
  add x0, x26, #G_TMP
  bl  _unlink
  b   9f
7: bl ___error
  ldr w23, [x0]
9: tbnz w21, #31, 1f
  mov w0, w21
  bl  _close
1: mov x0, x20
  bl  _free
  mov w0, w23
  LEAVE

// ---------------------------------------------------------------- the shell
// title(): file name and the dot in the close button
title:
  ENTER
  LA  x26, G
  add x1, x26, #G_PATH
  ldrb w9, [x1]
  cbz w9, 1f
  mov x0, #0
  bl  _CFStringCreateWithFileSystemRepresentation
  cbz x0, 1f
  mov x19, x0
  mov x2, x0
  ldr x0, [x26, #G_WIN]
  bl  "_objc_msgSend$setTitleWithRepresentedFilename:"
  mov x0, x19
  bl  _CFRelease
  b   2f
1: ldr x0, [x26, #G_WIN]
  LA  x2, c_empty
  bl  "_objc_msgSend$setRepresentedFilename:"
  ldr x0, [x26, #G_WIN]
  LA  x2, c_untitled
  bl  "_objc_msgSend$setTitle:"
2: ldr x0, [x26, #G_WIN]
  ldr w2, [x26, #G_DIRTY]
  bl  "_objc_msgSend$setDocumentEdited:"
  LEAVE

// alert(x0 NSString head, x1 NSString text, x2 table of button titles, 0 at its end) -> x0 1000 for the first button, 1001, ...
alert:
  ENTER
  mov x19, x0
  mov x20, x1
  mov x21, x2
  GOT x0, _OBJC_CLASS_$_NSAlert
  bl  _objc_opt_new
  mov x22, x0
  mov x2, x19
  bl  "_objc_msgSend$setMessageText:"
  mov x0, x22
  mov x2, x20
  bl  "_objc_msgSend$setInformativeText:"
1: ldr x2, [x21], #8
  cbz x2, 2f
  mov x0, x22
  bl  "_objc_msgSend$addButtonWithTitle:"
  b   1b
2: mov x0, x22
  bl  _objc_msgSend$runModal
  mov x19, x0
  mov x0, x22
  bl  _objc_release
  mov x0, x19
  LEAVE

// report(w0 error, x1 NSString head): nothing for 0. Keeps w0
report:
  ENTER
  mov w19, w0
  mov x20, x1
  cbz w0, 9f
  LA  x1, c_utf8
  cmp w19, #E_UTF8
  b.eq 1f
  LA  x1, c_kind
  cmp w19, #E_KIND
  b.eq 1f
  LA  x1, c_long
  cmp w19, #E_LONG
  b.eq 1f
  bl  _strerror
  mov x2, x0
  GOT x0, _OBJC_CLASS_$_NSString
  bl  "_objc_msgSend$stringWithUTF8String:"
  mov x1, x0
1: mov x0, x20
  LA  x2, b_ok
  bl  alert
9: mov w0, w19
  LEAVE

// save_as() -> w0 1 saved, 0 not. save_now() -> the same, asks for a name when there is none
save_as:
  ENTER
  GOT x0, _OBJC_CLASS_$_NSSavePanel
  bl  _objc_msgSend$savePanel
  mov x19, x0
  bl  _objc_msgSend$runModal
  cmp x0, #1
  b.ne 9f
  mov x0, x19
  bl  _objc_msgSend$URL
  bl  _objc_msgSend$fileSystemRepresentation
  bl  save
  b   save_end
save_now:
  LA  x0, G
  ldrb w9, [x0, #G_PATH]!
  cbz w9, save_as
  ENTER
  bl  save
save_end:                           // both frames are the same
  LA  x1, c_nosave
  bl  report
  mov w19, w0
  bl  title
  cmp w19, #0
  cset w0, eq
  LEAVE
9: mov w0, #0
  LEAVE

// may_go() -> w0 1 when the text may be replaced: it is saved, or the user gave it up
may_go:
  LA  x9, G
  ldr w9, [x9, #G_DIRTY]
  cbnz w9, 1f
  mov w0, #1
  ret
1: ENTER
  LA  x0, c_ask
  LA  x1, c_lose
  LA  x2, b_ask
  bl  alert
  cmp x0, #1000
  b.ne 2f
  bl  save_now
  LEAVE
2: cmp x0, #1002                    // Don't Save
  cset w0, eq
  LEAVE

// open_path(x0 C path) -> w0 1 opened
open_path:
  ENTER
  mov x19, x0
  bl  may_go
  cbz w0, 9f
  mov x0, x19
  bl  load
  LA  x1, c_noopen
  bl  report
  mov w19, w0
  bl  title
  cmp w19, #0
  cset w0, eq
9: LEAVE

// ---- methods: x0 self, x1 _cmd, x2 the first argument
m_changed:                          // textDidChange:
  LA  x9, G
  mov w10, #1
  str w10, [x9, #G_DIRTY]
  ldr x0, [x9, #G_WIN]
  mov w2, #1
  b   "_objc_msgSend$setDocumentEdited:"
m_file:                             // application:openFile: from Finder, the Dock, `open`, and a path on the command line
  ENTER
  mov x0, x3
  bl  _objc_msgSend$fileSystemRepresentation
  bl  open_path
  LEAVE
m_quit:                             // applicationShouldTerminate: 1 = now, 0 = cancel
  b   may_go
m_close:                            // windowShouldClose:
  ENTER
  bl  may_go
  cbz w0, 9f
  LA  x9, G
  str wzr, [x9, #G_DIRTY]           // the last window ends the app: do not ask a second time
9: LEAVE
m_last:                             // applicationShouldTerminateAfterLastWindowClosed:
  mov w0, #1
  ret
m_new:
  ENTER
  bl  may_go
  cbz w0, 9f
  LA  x26, G
  strb wzr, [x26, #G_PATH]
  ldr x0, [x26, #G_VIEW]
  LA  x2, c_empty
  bl  "_objc_msgSend$setString:"
  ldr x0, [x26, #G_VIEW]
  bl  _objc_msgSend$undoManager
  bl  _objc_msgSend$removeAllActions
  str wzr, [x26, #G_DIRTY]
  bl  title
9: LEAVE
m_open:
  ENTER
  GOT x0, _OBJC_CLASS_$_NSOpenPanel
  bl  _objc_msgSend$openPanel
  mov x19, x0
  bl  _objc_msgSend$runModal
  cmp x0, #1
  b.ne 9f
  mov x0, x19
  bl  _objc_msgSend$URL
  bl  _objc_msgSend$fileSystemRepresentation
  bl  open_path
9: LEAVE
m_save:
  b   save_now
m_saveas:
  b   save_as

// ---------------------------------------------------------------- start
// ui(): class, menus, window. Shows nothing yet. -> x0 NSApp
ui:
  ENTER
  GOT x0, _OBJC_CLASS_$_NSApplication
  bl  _objc_msgSend$sharedApplication
  mov x19, x0
  GOT x0, _OBJC_CLASS_$_NSObject
  LA  x1, t_class
  mov x2, #0
  bl  _objc_allocateClassPair
  mov x20, x0
  LA  x21, methods
1: ldr x0, [x21]
  cbz x0, 2f
  bl  _sel_registerName
  mov x1, x0
  ldp x2, x3, [x21, #8]
  mov x0, x20
  bl  _class_addMethod
  add x21, x21, #24
  b   1b
2: mov x0, x20
  bl  _objc_registerClassPair
  mov x0, x20
  bl  _objc_opt_new                 // +1 for ever: delegates are held weakly
  mov x20, x0
  mov x2, x0
  mov x0, x19
  bl  "_objc_msgSend$setDelegate:"
  GOT x0, _OBJC_CLASS_$_NSMenu
  bl  _objc_opt_new
  mov x22, x0                       // the bar
  LA  x21, menus
3: ldr x24, [x21], #8               // title of a menu
  cbz x24, 5f
  GOT x0, _OBJC_CLASS_$_NSMenu
  bl  _objc_alloc
  mov x2, x24
  bl  "_objc_msgSend$initWithTitle:"
  mov x23, x0
  GOT x0, _OBJC_CLASS_$_NSMenuItem
  bl  _objc_opt_new
  mov x25, x0
  mov x2, x23
  bl  "_objc_msgSend$setSubmenu:"
  mov x0, x22
  mov x2, x25
  bl  "_objc_msgSend$addItem:"
4: ldr x24, [x21], #8               // title, selector, key; 0 ends the menu
  cbz x24, 3b
  ldp x0, x25, [x21], #16
  bl  _sel_registerName
  mov x3, x0
  mov x0, x23
  mov x2, x24
  mov x4, x25
  bl  "_objc_msgSend$addItemWithTitle:action:keyEquivalent:"
  b   4b
5: mov x0, x19
  mov x2, x22
  bl  "_objc_msgSend$setMainMenu:"
  GOT x0, _OBJC_CLASS_$_NSWindow
  bl  _objc_alloc
  movi d0, #0
  movi d1, #0
  mov x9, #0x4085000000000000       // 672.0
  fmov d2, x9
  mov x9, #0x4080000000000000       // 512.0
  fmov d3, x9
  mov x2, #15                       // titled | closable | miniaturizable | resizable
  mov x3, #2
  mov w4, #0
  bl  "_objc_msgSend$initWithContentRect:styleMask:backing:defer:"
  mov x22, x0
  LA  x26, G
  str x0, [x26, #G_WIN]
  mov w2, #0
  bl  "_objc_msgSend$setReleasedWhenClosed:"
  mov x0, x22
  mov x2, x20
  bl  "_objc_msgSend$setDelegate:"
  GOT x0, _OBJC_CLASS_$_NSTextView
  bl  _objc_msgSend$scrollableTextView
  mov x23, x0
  mov x2, x0
  mov x0, x22
  bl  "_objc_msgSend$setContentView:"
  mov x0, x23
  bl  _objc_msgSend$documentView
  mov x24, x0
  str x0, [x26, #G_VIEW]
  LA  x21, off                      // plain text: nothing may rewrite what the user typed
6: ldr x0, [x21], #8
  cbz x0, 7f
  bl  _sel_registerName
  mov x1, x0
  mov x0, x24
  mov w2, #0
  bl  _objc_msgSend
  b   6b
7: mov x0, x24
  mov w2, #1
  bl  "_objc_msgSend$setAllowsUndo:"
  GOT x0, _OBJC_CLASS_$_NSFont
  fmov d0, #13.0
  bl  "_objc_msgSend$userFixedPitchFontOfSize:"
  mov x2, x0
  mov x0, x24
  bl  "_objc_msgSend$setFont:"
  mov x0, x24
  mov x2, x20
  bl  "_objc_msgSend$setDelegate:"
  mov x0, x22
  mov x2, x24
  bl  "_objc_msgSend$makeFirstResponder:"
  mov x0, x22
  bl  _objc_msgSend$center
  bl  title
  mov x0, x19
  LEAVE

_main:
  ENTER
  mov x19, x0
  mov x20, x1
  bl  _objc_autoreleasePoolPush
  mov w21, #0                       // 1 = --edit
  cmp w19, #4
  b.ne 1f
  ldr x0, [x20, #8]
  LA  x1, t_copy
  bl  _strcmp
  cbz w0, headless
  ldr x0, [x20, #8]
  LA  x1, t_edit
  bl  _strcmp
  mov w21, #1
  cbz w0, headless
1: bl ui
  mov x19, x0
  mov x2, #0                        // a normal app, also with no bundle around it
  bl  "_objc_msgSend$setActivationPolicy:"
  LA  x9, G
  ldr x0, [x9, #G_WIN]
  mov x2, #0
  bl  "_objc_msgSend$makeKeyAndOrderFront:"
  mov x0, x19
  mov w2, #1
  bl  "_objc_msgSend$activateIgnoringOtherApps:"
  mov x0, x19
  bl  _objc_msgSend$run
  mov w0, #0
  LEAVE
headless:
  bl  ui
  ldr x0, [x20, #16]
  bl  load
  cbnz w0, 8f
  cbz w21, 2f
  LA  x26, G
  ldr x0, [x26, #G_VIEW]
  LA  x2, c_typed
  mov x3, #-1                       // location NSNotFound: at the insertion point
  movk x3, #0x7fff, lsl #48
  mov x4, #0
  bl  "_objc_msgSend$insertText:replacementRange:"
  mov w0, #E_KIND
  ldr w9, [x26, #G_DIRTY]           // did textDidChange: arrive
  cbz w9, 8f
2: ldr x0, [x20, #24]
  bl  save
  cbz w0, 9f
8: mov w19, w0
  LA  x0, t_err
  str x19, [sp]
  bl  _printf
  mov w0, #1
9: LEAVE

// ---------------------------------------------------------------- data
.section __TEXT,__cstring,cstring_literals
t_x:     .asciz ".save.XXXXXX"
t_class: .asciz "McDocument"
t_copy:  .asciz "--copy"
t_edit:  .asciz "--edit"
t_err:   .asciz "error %d\n"        // errno, or E_ above
v1:      .asciz "v@:@"
b1:      .asciz "B@:@"
b2:      .asciz "B@:@@"
q1:      .asciz "Q@:@"
s1:  .asciz "textDidChange:"
s2:  .asciz "application:openFile:"
s3:  .asciz "applicationShouldTerminate:"
s4:  .asciz "applicationShouldTerminateAfterLastWindowClosed:"
s5:  .asciz "windowShouldClose:"
s6:  .asciz "newDocument:"
s7:  .asciz "openDocument:"
s8:  .asciz "saveDocument:"
s9:  .asciz "saveDocumentAs:"
a1:  .asciz "terminate:"
a2:  .asciz "undo:"
a3:  .asciz "redo:"
a4:  .asciz "cut:"
a5:  .asciz "copy:"
a6:  .asciz "paste:"
a7:  .asciz "selectAll:"
a8:  .asciz "performClose:"
o1:  .asciz "setRichText:"
o2:  .asciz "setAutomaticQuoteSubstitutionEnabled:"
o3:  .asciz "setAutomaticDashSubstitutionEnabled:"
o4:  .asciz "setAutomaticTextReplacementEnabled:"
o5:  .asciz "setAutomaticSpellingCorrectionEnabled:"
.section __TEXT,__ustring
.p2align 1
u_typed: .hword 't', 'y', 'p', 'e', 'd', 0xd83d, ' ', 'a', 'f', 't', 'e', 'r'      // the first half of an emoji, alone
.equ TYPED, (. - u_typed) / 2
.section __DATA,__cfstring
.p2align 3
c_typed: .quad ___CFConstantStringClassReference, 0x7d0, u_typed, TYPED
CF c_empty, ""
CF c_untitled, "Untitled"
CF c_ask, "Do you want to save the changes?"
CF c_lose, "Your changes are lost if you do not save them."
CF c_noopen, "The file did not open."
CF c_nosave, "The file is not saved. Your text is still here."
CF c_utf8, "It is not UTF-8 text."
CF c_kind, "It is not a plain file."
CF c_long, "It is larger than 1 GB."
CF n_app, "TITLE"
CF n_quit, "Quit TITLE"
CF n_file, "File"
CF n_new, "New"
CF n_open, "Open..."
CF n_close, "Close"
CF n_save, "Save"
CF n_saveas, "Save As..."
CF n_edit, "Edit"
CF n_undo, "Undo"
CF n_redo, "Redo"
CF n_cut, "Cut"
CF n_copy, "Copy"
CF n_paste, "Paste"
CF n_all, "Select All"
CF n_ok, "OK"
CF n_cancel, "Cancel"
CF n_dont, "Don't Save"
CF k_q, "q"
CF k_n, "n"
CF k_o, "o"
CF k_w, "w"
CF k_s, "s"
CF k_S, "S"
CF k_z, "z"
CF k_Z, "Z"
CF k_x, "x"
CF k_c, "c"
CF k_v, "v"
CF k_a, "a"

.section __DATA,__const
.p2align 3
b_ok:  .quad n_ok, 0
b_ask: .quad n_save, n_cancel, n_dont, 0
menus: .quad n_app,  n_quit, a1, k_q, 0
       .quad n_file, n_new, s6, k_n, n_open, s7, k_o, n_close, a8, k_w, n_save, s8, k_s, n_saveas, s9, k_S, 0
       .quad n_edit, n_undo, a2, k_z, n_redo, a3, k_Z, n_cut, a4, k_x, n_copy, a5, k_c, n_paste, a6, k_v, n_all, a7, k_a, 0
       .quad 0
methods:                            // selector, code, types
  .quad s1, m_changed, v1
  .quad s2, m_file, b2
  .quad s3, m_quit, q1
  .quad s4, m_last, b1
  .quad s5, m_close, b1
  .quad s6, m_new, v1
  .quad s7, m_open, v1
  .quad s8, m_save, v1
  .quad s9, m_saveas, v1
  .quad 0
off: .quad o1, o2, o3, o4, o5, 0
.section __DATA,__objc_imageinfo,regular,no_dead_strip
  .long 0, 64
.zerofill __DATA,__bss,G,G_SIZE,3
