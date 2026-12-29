// Training guide for NexWipe Eraser: all its words in one place. eraser-guide.test.ts compares the laptop screen's
// messages here with the eraser's own files, so the guide cannot fall behind. Every later part extends it.

export const EXAMPLE_CODE = "7BC334";

export const NOT_YET =
  "NexWipe Eraser is a preview. The stick image is not released yet, so nobody can erase with it today. Reports are not in the app yet: they stay on the stick, and they are not certificates.";

export const SAFETY_RULES = [
  {
    rule: "Erased data cannot come back.",
    why: "Nobody can undo it, not even NexWipe. If you are not sure about a laptop, stop and ask.",
  },
  {
    rule: "Compare the drive before you type ERASE.",
    why: "The model and serial number on the screen must be the drive you want to erase. Unplug other drives first.",
  },
  {
    rule: "Plug in the charger.",
    why: "If the power goes off, the erase stops and the drive is not erased.",
  },
  {
    rule: "Leave the stick in and the laptop on until the result is shown.",
    why: "The report is written to the stick. Switching off can damage a drive that is erasing itself.",
  },
  {
    rule: "Only “Erased” means erased.",
    why: "“Not erased”, “Stopped erasing” in the app or a black screen do not count. Treat that laptop as if all its data is still there.",
  },
];

/** Buttons quoted in the steps; the test checks that they exist on the laptop screen. */
export const BUTTONS = {
  wifi: "Wi-Fi…",
  erase: "Erase…",
  dry: "Show what would happen (erases nothing)",
  yes: "Yes, erase",
  practice: "Practice (erases nothing)…",
  report: "Report",
};

export const MAKE_STICK = [
  "Take a spare USB stick of 4 GB or more. Everything on it will be deleted. If it was a NexWipe stick before, first copy its reports folder to your computer: today the reports are only on the stick.",
  "In the NexWipe app, open Prepare stick and download the eraser image.",
  "Open balenaEtcher (a free program). Choose Flash from file and pick the image. Choose the USB stick. Check its name and size, then click Flash.",
  "On the Prepare stick page, make a setup file. Give it a name you will recognise, for example “Warehouse 1”. Add your guest Wi-Fi if you have no network cable.",
  "Copy the setup file onto the drive named NEXWIPE. The same file works for many sticks.",
  "Put a label on the stick, so you can tell your sticks apart.",
];

export const APPROVE_STICK = [
  "Start any laptop from the new stick, with internet. The screen shows a 6-character code. Write the code on the stick’s label.",
  "In the NexWipe app, open Sticks. Find the same code. Approve only codes you can see on your own laptops.",
  "Tick the stick, click Approve, and confirm.",
  "Within about a minute the laptop shows “Ready to erase until …”.",
];

export const LOST_STICK = [
  "Open Sticks, tick the lost stick and click Block. Do it at once.",
  "The stick stops at its next contact with NexWipe. If it never goes online, it can still erase until its permit ends, at most 30 days.",
  "A blocked stick cannot be unblocked. To use it again, copy its reports folder to your computer, write the image again and approve it again.",
];

export const NEW_SETUP_FILE =
  "A new setup file, for example after a new Wi-Fi password: delete the old file on the stick, copy the new one, start a laptop with internet and approve it again. Until then the stick keeps its old approval.";

export const THIRTY_DAYS =
  "An approved stick may erase for 30 days without internet. Every day it goes online gives it 30 new days. So connect each stick at least once a week and it never runs out.";

export const ERASE_LAPTOP: { step: string; image?: GuideImage }[] = [
  { step: "Switch the laptop off. Unplug other USB drives. Plug in the charger and the stick." },
  {
    step: "Switch it on and press the start-up key again and again: Dell F12, HP F9 or Esc, Lenovo F12, ASUS F8 or Esc. If Windows starts, you were too late: switch off and try again. In the list, choose the USB stick.",
  },
  {
    step: `Wait for the NexWipe Eraser screen. Read the bar at the top. For Wi-Fi, click “${BUTTONS.wifi}” and choose your network. A cable needs no setup.`,
    image: "waiting",
  },
  { step: "Go on only when the bar is green and says “Ready to erase”.", image: "ready" },
  {
    step: `Find the drive. Click “${BUTTONS.erase}”. Compare the model and serial number. Choose the erasure standard your company uses; if nobody told you which one, ask first.`,
  },
  {
    step: `Type ERASE in capital letters and click “${BUTTONS.yes}”. From now on the data is being destroyed.`,
    image: "confirm",
  },
  {
    step: "Wait. The screen shows the progress. Leave the stick in and the charger connected. Never switch off while it says “DO NOT SWITCH OFF”.",
    image: "erasing",
  },
  {
    step: `Read the result. Green “Erased” means it worked. “Not erased” means the data can still be there. Click “${BUTTONS.report}” to read the report; it is kept on the stick.`,
    image: "erased",
  },
  {
    step: "If the laptop has more than one drive, erase every drive. Then hold the power button to switch off, and only now take out the stick.",
  },
];

export type GuideImage = "waiting" | "ready" | "confirm" | "erasing" | "erased" | "practice";

export const IMAGE_ALT: Record<GuideImage, string> = {
  waiting: "Grey bar: Waiting for approval, with the stick’s 6-character code in large letters.",
  ready: "Green bar: Ready to erase until a date. Below it the drive with a red Erase button.",
  confirm:
    "Window “Erase this drive?” with model and serial number and the box for the word ERASE.",
  erasing: "The drive with the word Erasing, the percentage and a progress bar.",
  erased: "The drive with the green word Erased.",
  practice: "Window “Practice — nothing is erased” listing what would happen.",
};

/** What the bar at the top of the laptop screen says. Titles are the screen's exact words. */
export const SCREEN_STATES = [
  { state: "ready", title: "Ready to erase until 28 Jan 2027", todo: "All good. You can erase." },
  {
    state: "ends_soon",
    title: "Ready to erase — permit ends soon: 28 Jan 2027",
    todo: "You can still erase. Connect the stick to the internet today to get 30 more days.",
  },
  { state: "starting", title: "Starting…", todo: "Wait a few seconds." },
  {
    state: "waiting",
    title: `Waiting for approval — stick ${EXAMPLE_CODE}`,
    todo: "Tell your owner or admin the code. They approve it in the app under Sticks.",
  },
  {
    state: "approved",
    title: "Approved, getting the permit…",
    todo: "Keep the laptop online for a minute. If it stays like this, tell your owner or admin.",
  },
  {
    state: "no_internet",
    title: "No internet",
    todo: "Plug in a network cable or choose a Wi-Fi. The stick must be online once to be approved.",
  },
  {
    state: "no_setup",
    title: "No setup file on this stick",
    todo: "Put the stick in a computer and copy the setup file onto the drive named NEXWIPE.",
  },
  {
    state: "bad_setup",
    title: "The setup file does not work",
    todo: "Read the reason on the screen. Usually an admin makes a new setup file and copies it onto the stick. Keep only one setup file on the stick.",
  },
  {
    state: "expired",
    title: "The permit has ended",
    todo: "Connect the stick to the internet once. It gets 30 new days by itself.",
  },
  {
    state: "clock",
    title: "The laptop's clock is wrong",
    todo: "Connect the laptop to the internet. If that does not help, set the date and time in the laptop’s BIOS settings.",
  },
  {
    state: "unplugged",
    title: "The USB stick is not plugged in",
    todo: "Do not switch off while a drive is erasing: a running erase continues. When nothing is running, plug the stick in and restart the laptop.",
  },
  {
    state: "blocked",
    title: "This stick is blocked",
    todo: "It cannot erase any more. Give it to your owner or admin.",
  },
  {
    state: "not_enabled",
    title: "Erasing is not switched on for your company",
    todo: "Your owner or admin contacts NexWipe.",
  },
  {
    state: "no_usb_serial",
    title: "This USB stick cannot be used",
    todo: "It has no serial number. Make a new stick with another USB stick, best from a known brand.",
  },
  {
    state: "stick_problem",
    title: "Problem with the USB stick",
    todo: "Read the reason on the screen. Plug the stick in and restart the laptop. If it happens again, use another stick.",
  },
];

/** What can stand next to one drive; `says` is the start of the screen's exact words. */
export const DRIVE_MESSAGES: { says: string; shown?: string; todo: string }[] = [
  {
    says: "This drive's hidden areas could not be read",
    todo: "This stick cannot erase this drive. Do not try again and again: set the laptop aside.",
  },
  {
    says: "This drive has a hidden area that this stick cannot remove",
    todo: "This stick cannot erase this drive. Set the laptop aside.",
  },
  {
    says: "This drive has hidden sections that this stick cannot erase",
    todo: "This stick cannot erase this drive. Set the laptop aside.",
  },
  {
    says: "On SATA drives this stick can only overwrite",
    todo: "Choose another erasure standard from the list.",
  },
  {
    says: "This stick erases internal NVMe and SATA drives only.",
    todo: "This kind of drive is not supported yet. Set the laptop aside.",
  },
  {
    says: "Plug the laptop into mains power before a drive erases itself.",
    todo: "Plug in the charger and start again.",
  },
  {
    says: "The drive changed since the scan. Scan again.",
    todo: "Click “Scan again” and compare the model and serial number again.",
  },
  {
    says: "was interrupted at step",
    shown: "A wipe with … was interrupted",
    todo: "The power went off during an erase, so the drive is not erased. Start the same standard again.",
  },
];

export const CANNOT_ERASE =
  "A drive that cannot be erased never leaves as erased. Put a “NOT ERASED” label on the laptop, keep it apart from the finished ones, and tell your admin. The drive is set aside for scrap.";

export const SESSION = [
  { minutes: 5, what: "Read the five safety rules aloud. Ask everyone to repeat rule 5." },
  {
    minutes: 5,
    what: "Show the pictures of the laptop screen. Explain grey, green, yellow and red.",
  },
  {
    minutes: 10,
    what: `Practice: everyone starts a laptop from a stick, reads the model and serial number aloud, and clicks “${BUTTONS.practice}” (on a stick that is ready: “${BUTTONS.erase}”, then “${BUTTONS.dry}”). Nobody types ERASE.`,
  },
  { minutes: 7, what: "The ten questions below. Everyone answers alone, then compare." },
  { minutes: 3, what: "Hand out the bench cards. Say who to ask when something is wrong." },
];

export const PRACTICE_NOTE =
  "Use a laptop with nothing important on it, even for practice. The practice run erases nothing and also works on a stick that is not approved yet. You need the released stick image for it; until then, train with the pictures.";

export const QUIZ = [
  { q: "Can erased data be brought back?", a: "No. Nobody can undo it." },
  {
    q: "What do you compare before you type ERASE?",
    a: "The drive’s model and serial number on the screen with the drive you want to erase.",
  },
  {
    q: "Which single word means that a drive is really erased?",
    a: "“Erased”, in green on the laptop screen.",
  },
  {
    q: "The app says “Stopped erasing” for a stick. Is the drive erased?",
    a: "You don’t know yet. Read the result on the laptop or in the report on the stick.",
  },
  {
    q: "The power went off during an erase. What now?",
    a: "The drive is not erased. Start the laptop from the stick and start the erase again.",
  },
  { q: "When may you take out the stick?", a: "After the result is shown and the laptop is off." },
  {
    q: "The internet stops during an erase. Do you stop the erase?",
    a: "No. The erase goes on without internet.",
  },
  {
    q: "How long can an approved stick erase without internet?",
    a: "At most 30 days. Each day online gives 30 new days.",
  },
  {
    q: "A stick is lost. What does the admin do?",
    a: "Block it at once in the app, under Sticks.",
  },
  {
    q: "The screen says “CANNOT ERASE”. What do you do with the laptop?",
    a: "Label it “NOT ERASED”, keep it apart and tell your admin.",
  },
];

export const CARDS = [
  {
    title: "Admin card",
    lines: [
      "New stick: image with balenaEtcher, then copy the setup file onto NEXWIPE.",
      "Approve only a code you can see on your own laptop.",
      "Connect every stick to the internet at least once a week.",
      "Lost stick: Sticks → tick → Block. At once.",
      "Use a guest Wi-Fi in the setup file: its password can be read on the stick.",
      "“Stopped erasing” in the app is not a result. Read the report on the stick.",
      "Drive that cannot be erased: keep it apart, set aside for scrap.",
    ],
  },
  {
    title: "Technician card",
    lines: [
      "Laptop off. Other USB drives out. Charger in. Stick in.",
      "Switch on, press the start-up key: Dell F12 · HP F9 or Esc · Lenovo F12 · ASUS F8 or Esc.",
      "Go on only when the bar is green: “Ready to erase”.",
      "Compare model and serial number. Not sure? Stop and ask.",
      `Type ERASE, click “${BUTTONS.yes}”.`,
      "Leave the stick in and the laptop on until the result is shown.",
      "Green “Erased” = done. Anything else = NOT ERASED: label it, keep it apart, tell your admin.",
      "Erase every drive in the laptop.",
    ],
  },
];
