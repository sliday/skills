# One assembly core on Mac, iPhone and iPad, and into the store

From a game of about 30,000 lines of ARM64 assembly that ran on macOS first. Measured December 2026: M4 Max, macOS 26.7, Xcode 27.2, iOS 27.2 Simulator. Not checked on a real phone: speed, 120 Hz, haptics. Lines marked *docs* come from Apple's documentation, not from a run.

## Split first: core and host

The core (simulation, game, pixels, text, sound) imports only `calloc free memcpy bzero clock_gettime_nsec_np dispatch_apply_f __sincosf_stret`. It knows no UI framework. A host per platform owns window, touch, display link and audio unit, and calls about a dozen functions:

`core_start(argc, argv, dir)`, then each frame `core_begin`, `core_size(w, h, scale, insets)` only on a change, `core_frame(target_s, frame_s)`, `core_render(px, stride)`, show, `core_end`, `core_requests()` (bits: haptics, events). `core_audio(buf, n)` comes from the audio thread, `core_action(id, down)` from keys and touch.

- With that split the iOS port changed no instruction of the core. The hosts are 550 lines (Mac) and 1,900 lines plus 1,500 for touch (iOS).
- Put headless modes in the core, not in a host: `--e2e DIR W H --scale S --insets T,B,L,R --ui BITS` renders every phone and tablet on the Mac with no Simulator.
- A services file (Game Center) gets its host hook as an argument. It imports no host symbol, so a C test can link it.

## Assemble for iOS

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer        # no xcode-select needed
xcrun --sdk iphonesimulator as -arch arm64 -target arm64-apple-ios17.0-simulator -I . f.s -o f.o
xcrun --sdk iphoneos        as -arch arm64 -target arm64-apple-ios17.0 -mcpu=apple-a12 -I . f.s -o f.o
xcrun --sdk iphonesimulator ld -arch arm64 -platform_version ios-simulator 17.0 27.2 -syslibroot "$SDK" ...
```

- `.build_version macos, 14, 0` in a source beats `-target`: the object is a macOS object and ld refuses it. Leave the line out, or blank it at build time.
- The default device CPU is A7 level. It rejects LSE (`stsetl`, `swpal`) and half floats. `-mcpu=apple-a12` takes both; then set the store key `iphone-ipad-minimum-performance-a12` so that older devices never get the app.
- The bundle is flat (no `Contents/`), with a binary plist. `.incbin` for fonts and tables means no resource files.

## The UIKit host from asm

- Make the classes with `objc_allocateClassPair` before `UIApplicationMain`; UIKit finds the scene delegate by its name in Info.plist. Use the scene life cycle only, the app delegate one is deprecated in the 26 SDKs.
- Picture: an IOSurface as layer `contents` and a CAMetalLayer both ran at 60 Hz with no missed frame. The IOSurface had the lower p99 (4.5 to 6.8 ms against 6.0 to 9.9, on the Mac's cores) and is the Mac code. Apple does not document it for iOS, so keep the Metal path.
- `safeAreaInsets` is 4 doubles, top left bottom right, in d0-d3. Pixels = points times `displayScale`, rounded.
- Audio: ambient session, RemoteIO, float stereo. Pause and save on resign active; stop audio and the display link in the background.
- Touch: keep the recognizer in its own file with no UIKit in it, `tr_down/move/up(id, t, x, y)`. A C test then runs 100 checks in a moment. Independent review of that file against its rule list found 9 bugs; `mc lint` found a tenth after release.

## Blocks from asm

GameKit and most new APIs take blocks. A block that captures nothing is a constant:

`isa = __NSConcreteGlobalBlock`, flags `0x50000000` (global, has signature), reserved 0, invoke, descriptor `{0, 32, signature}`. Signature `v16@?0@8` = one object argument. The invoke function gets the block in x0, the arguments from x1.

A handler may run on any thread. Let it only retain what it got, write one entry into a ring, and add to a counter. The frame loop reads both. No UI call in the handler.

## Simulator, headless

- `simctl create`, `boot`, `bootstatus -b`, `install`, `launch`, `io screenshot`, `shutdown`. Simulator.app never opens. Give each call a time limit; a screenshot hung for minutes once.
- `launch --stdout=PATH`: on iOS 27 the path lands inside the device's own data folder, and a path on an external volume fails with "did not return a process handle". Both look like an app that printed nothing. `--console-pty` works.
- The app gone from the screenshot can be the normal end of a timed run. Run it again with a longer time before you hunt a crash.
- It runs your code on the Mac's cores at 60 Hz: it proves the path, not the speed.

## Store: signing with no Xcode project

1. An App ID, one Apple Distribution certificate, an installer certificate for the Mac package, a store profile per platform. The company team, not the free personal one: only a paid team has App Store Connect.
2. `CSSMERR_TP_NOT_TRUSTED` with a good certificate: Apple's intermediate (WWDR G3) is missing from the keychain.
3. Put the profile in the bundle (`Contents/embedded.provisionprofile`, `embedded.mobileprovision`), readable by all (mode 644). Sign with entitlements that hold the application identifier and the team identifier.
4. Mac: the sandbox entitlement; `$HOME` then is the container, so the save moves there. `productbuild --component APP /Applications --sign INSTALLER`. iOS: `Payload/NAME.app` zipped.
5. `codesign` can wait for ever behind a keychain dialog. Set a time limit and say so to the user.
6. Upload with Transporter, or with an App Store Connect API key: `xcrun altool --upload-app -f FILE -t ios` (`-t macos`) `--apiKey ID --apiIssuer ID`; `--validate-app` first sends nothing to the store. "unable to find utility altool" means that Command Line Tools is the active developer folder: set `DEVELOPER_DIR` as above.
7. A build number works once per platform, even when the build was never used ("bundle version must be higher", -19232). Raise it for each upload, and keep the file of each.
8. Open the package again and check it: version, `codesign --verify`, entitlements, and a string or picture that only the new code has.

**An entitlement is part of the feature.** The game linked GameKit, called it and passed its tests in a fake mode for three store builds. No build had `com.apple.developer.game-center` in profile and signature, so GameKit refused each call. An ad hoc build with that entitlement is killed at start, so no local run shows the gap. Let the packaging script read the profile, switch the entitlement on by itself, and print a loud line when it is off.

What a portal wants by hand (capability, profiles, leaderboards, achievements, images) the App Store Connect API takes from a script: ES256 token by `openssl dgst -sign` (turn DER into 64 raw bytes), v2 paths for Game Center (v1 is deprecated), image upload in three steps (reserve, PUT the parts, PATCH `uploaded`). Make it so that a second run makes nothing twice, and test it against a small stand-in server first.

To change the build of a version that waits for review, this order worked by API: upload and wait for `VALID`; PATCH the `reviewSubmissions` with `canceled`; set the build of the version; POST `gameCenterAppVersions` and PATCH `enabled`; make a new submission per platform, add the version and each leaderboard and achievement version as items; PATCH `submitted`. Uploading first keeps the place in the queue when the upload fails. Ask the owner before the cancel: the place in the queue is lost.
