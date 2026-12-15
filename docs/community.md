# Team and workspace survey

[Open AngySync](https://angysync.robotarn.org/) · [English survey](https://angysync.robotarn.org/survey/?lang=en) · [ตอบแบบสำรวจภาษาไทย](https://angysync.robotarn.org/survey/?lang=th) · [简体中文问卷](https://angysync.robotarn.org/survey/?lang=zh-CN) · [日本語のアンケート](https://angysync.robotarn.org/survey/?lang=ja) · [All guides](README.md)

**RoboTarn** · Thanawat Sukamporn and Tanakorn suansan<br />
For project work and partnerships, email [thanawatsukamporn@gmail.com](mailto:thanawatsukamporn@gmail.com). You can also open **Team & contact** on the sign-in page or in your profile. Donations are currently closed.

## แบบสำรวจบริการฝากงาน

หน้าแบบสำรวจและหน้าติดต่อใช้ภาษาเดียวกับแดชบอร์ด กดเปลี่ยนภาษามุมบนของหน้าได้โดยคำตอบและข้อความที่กำลังพิมพ์ยังอยู่ ถ้าเปิดลิงก์ที่ระบุภาษาไว้ ระบบจะใช้ภาษานั้นก่อน

แบบสำรวจมี 4 ข้อ คุณอยากฝากทั้งโปรเจกต์ไว้กับ RoboTarn ฝากเฉพาะไฟล์หรือประวัติงาน หรือเก็บทุกอย่างไว้กับทีมเอง อีก 3 ข้อถามถึงวิธีส่งต่องานให้เพื่อน พื้นที่ที่ต้องใช้ และฟีเจอร์ที่สำคัญกับทีมที่สุด

[เปิดแบบสำรวจ](https://angysync.robotarn.org/survey/?lang=th) ได้โดยไม่ต้องเข้าสู่ระบบ ส่งต่อให้เพื่อนได้จาก **Team & contact → Copy survey link** หรือกด **คัดลอกลิงก์แบบสำรวจ** หลังตอบเสร็จ ลิงก์นี้ไม่ให้สิทธิ์เข้าห้อง เราเก็บยอดรวมแยกตามตัวเลือกและใช้รหัสสุ่มป้องกันการส่งซ้ำ แบบสำรวจไม่ขอชื่อ อีเมล หรือไฟล์ในโปรเจกต์

แนวคิดการเปิดโฟลเดอร์เดียวกันเพื่อทำงานต่อทันทีอยู่ระหว่างสำรวจ รุ่นปัจจุบันยังใช้ Git ของทีมและแชร์ไฟล์ที่เลือกผ่าน **Shared files**

<p align="center"><a href="https://angysync.robotarn.org/survey/?lang=th"><img src="images/survey-handoff.png" width="760" alt="คำถามที่สอง เลือกวิธีส่งต่องานผ่านโฟลเดอร์กลาง จุดบันทึก หรือ Git" /></a></p>

**ผู้ดูแลที่ได้รับสิทธิ์** เปิดโปรเจกต์ที่ตั้งค่าไว้ แล้วกดโปรไฟล์ → **Team & contact → Survey results → ไทย → ดาวน์โหลด CSV** ภาพด้านล่างใช้คำตอบตัวอย่างจากระบบทดสอบ

## What the four questions measure

The survey and [inquiry form](https://angysync.robotarn.org/sponsor/) open in the dashboard language. A link can request a specific language. Switching languages keeps the current answers or draft and saves the preference in this browser.

| Question | What we want to learn |
| --- | --- |
| Hosting | Would you trust RoboTarn with working files, selected assets or only task history? Would you prefer to self-host? |
| Handoff | When one person stops mid-task, should a teammate open the latest save, a checkpoint or a Git branch? |
| Storage | How much space would one workspace need, including old versions? |
| Priorities | Choose up to three needs, such as recovery, access controls, data export, remote execution, large files, agent APIs, Discord or cost controls. |

A persistent working folder is a proposal. Today, your checkout stays on your machine and you choose what to publish in [Shared files](workspace.md). Taking the survey does not enroll you in a service. Use **Team & contact → Copy survey link** to share the public form without inviting someone into your workspace.

## View results

1. Sign in as the designated owner and select the project associated with that membership.
2. Open your profile, then **Team & contact → Survey results**. Other project owners and members cannot open the results.
3. Choose **English**, **ไทย**, **简体中文** or **日本語** and select **Download CSV**. The export contains one row per choice, with a stable code, translated label, vote count and total responses. Percentages use all submissions as the denominator. The last question allows several votes per submission.

<p align="center"><img src="images/survey-results.png" width="460" alt="Example with one local test response, the language switch and Download CSV" /></p>

The screenshot uses a disposable test server. No individual answers are available for download.

## Data and privacy

- Anyone can answer without joining a workspace. The form sends fixed choices and a random receipt to the server serving the form. It omits browser credentials.
- The application stores counters for each choice. It keeps no survey rows linking a person, project, IP address or complete set of answers. A hosting provider or reverse proxy may have separate request logs.
- A hashed receipt prevents counting the same submission twice for 24 hours. Expired receipts are removed on the next accepted write. The browser keeps a completion marker when local storage is available. A different browser can submit again, so use these figures as feedback rather than a verified headcount.
- The server accepts up to 60 new responses per minute and 5,000 per rolling 24 hours. Hosts can close the survey without deleting totals.

## Self-hosted installations

A new installation collects no survey responses. The **Service survey** link opens RoboTarn’s public form only when clicked. The dashboard contacts its own server for settings. A self-hosted operator can opt in to run an independent survey on their own host. Responses then stay with that host.

1. Choose an existing project owner. Read the `me` member ID from an authenticated [`GET /v1/state`](api.md#identity-and-messaging) for that project and confirm that `role` is `owner`. Never use a token, password or operator key here.
2. Create `community.json` next to `workspace.sqlite` in the private data directory. For `angysync host` the default is `~/.angysync/host/data`. For `angysync serve` it is `~/.angysync/server` or the directory set with `--data`. Respect any custom `ANGYSYNC_HOME`.
3. Replace the placeholder below with the 24-character member ID and restart the host. Check `GET /v1/community` and open `/survey/`. Keep the configuration outside the repository and the web directory.

```json
{
  "survey_owner": "<owner member ID>"
}
```

Remove `survey_owner` and restart to disable collection and access to the results. The totals remain in the database. Back up the private configuration with the [provider data](provider.md#data-and-recovery). Never publish the configuration, database or credentials.

### Optional support link

Leave `ko_fi` absent while donations are closed. When the host has a verified Ko-fi profile, its operator can set `ko_fi` in the same file to the public profile handle and restart. Only letters, digits and underscores are accepted, up to 40 characters. The link opens that profile on Ko-fi. AngySync never asks for payment credentials or processes transfers.
