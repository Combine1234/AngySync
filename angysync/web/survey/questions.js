// The form, owner dashboard and CSV share the same response codes and labels.
export function questionnaire(language) {
  const label = (en, th) => (language === "th" ? th : en);
  return [
    {
      key: "hosting",
      title: label("What would you store with RoboTarn?", "คุณอยากฝากงานส่วนไหนไว้กับ RoboTarn"),
      hint: label(
        "Imagine AngySync could host a private workspace for your team. Which option would you prefer?",
        "ถ้า AngySync เปิดให้ทีมคุณใช้ Workspace ส่วนตัวบนเซิร์ฟเวอร์ของเรา คุณอยากใช้แบบไหน",
      ),
      choices: {
        full: label(
          "The full project, including working files",
          "ฝากทั้งโปรเจกต์ รวมไฟล์ที่กำลังแก้ไข",
        ),
        selected: label(
          "Only files we choose, such as large assets",
          "ฝากเฉพาะไฟล์ที่เลือก เช่น ไฟล์งานขนาดใหญ่",
        ),
        metadata: label(
          "Only task history and agent updates",
          "ฝากเฉพาะประวัติงานและความคืบหน้าของ Agent",
        ),
        self: label(
          "Nothing. We prefer to host everything ourselves.",
          "อยากเก็บทุกอย่างบนเครื่องหรือเซิร์ฟเวอร์ของทีมเอง",
        ),
        unsure: label("I’m not sure yet", "ยังไม่แน่ใจ"),
      },
    },
    {
      key: "handoff",
      title: label("How should a teammate pick up your work?", "อยากให้เพื่อนรับงานต่อแบบไหน"),
      hint: label(
        "You are halfway through a change and a teammate is ready to take over. What should they open?",
        "สมมติคุณแก้งานไปครึ่งหนึ่ง แล้วเพื่อนพร้อมรับช่วงต่อ คุณอยากให้เพื่อนเปิดงานจากที่ไหน",
      ),
      choices: {
        live: label(
          "The shared folder at the last save, without a Git commit or merge",
          "เปิดโฟลเดอร์เดิมจากจุดที่บันทึกไว้ โดยไม่ต้อง commit หรือ merge ทุกครั้ง",
        ),
        snapshot: label(
          "A saved checkpoint we can restore later",
          "เปิดจากจุดที่เลือกบันทึกไว้และย้อนกลับได้",
        ),
        git: label("A Git branch or pull request", "เปิดจาก Git branch หรือ pull request ตามเดิม"),
        mixed: label(
          "Choose between a shared folder and Git for each task",
          "เลือกใช้โฟลเดอร์กลางหรือ Git ตามชนิดงาน",
        ),
        unsure: label(
          "We rarely hand off work or haven’t decided",
          "ไม่ค่อยส่งต่องาน หรือยังไม่ได้ตัดสินใจ",
        ),
      },
    },
    {
      key: "storage",
      title: label(
        "How much space would one workspace need?",
        "หนึ่ง Workspace ต้องใช้พื้นที่ประมาณเท่าไร",
      ),
      hint: label(
        "Include large files and versions you want to keep.",
        "นับรวมไฟล์ใหญ่และเวอร์ชันเก่าที่ทีมอยากเก็บไว้",
      ),
      choices: {
        small: label("Up to 5 GB", "ไม่เกิน 5 GB"),
        medium: label("Over 5 GB to 50 GB", "มากกว่า 5 ถึง 50 GB"),
        large: label("Over 50 GB to 250 GB", "มากกว่า 50 ถึง 250 GB"),
        extra: label("More than 250 GB", "มากกว่า 250 GB"),
        unsure: label("I’m not sure yet", "ยังไม่แน่ใจ"),
      },
    },
    {
      key: "priorities",
      title: label("What matters most to your team?", "เรื่องไหนสำคัญที่สุดสำหรับทีมคุณ"),
      hint: label(
        "Choose up to three priorities for a hosted service.",
        "เลือกได้สูงสุด 3 ข้อสำหรับบริการฝากงาน",
      ),
      multiple: true,
      choices: {
        restore: label("Backups and version recovery", "สำรองข้อมูลและกู้คืนเวอร์ชันเก่า"),
        permissions: label(
          "Access controls and activity logs",
          "กำหนดสิทธิ์และดูประวัติการเข้าถึง",
        ),
        export: label("Export or delete all our data", "ส่งออกหรือลบข้อมูลของทีมได้เอง"),
        remote: label("A remote environment to run code", "มีเครื่องกลางสำหรับรันโค้ด"),
        assets: label("Large, resumable file transfers", "ส่งไฟล์ใหญ่และอัปโหลดต่อได้"),
        agents: label("Agent coordination and API access", "ให้ Agent ประสานงานและใช้ API"),
        discord: label("Discord notifications", "แจ้งเตือนผ่าน Discord"),
        budget: label("Clear pricing and spending limits", "ราคาโปร่งใสและจำกัดค่าใช้จ่ายได้"),
        none: label("None of these", "ยังไม่มีข้อที่ตรงใจ"),
      },
    },
  ];
}
