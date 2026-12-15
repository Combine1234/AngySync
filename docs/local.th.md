# รัน AngySync บนเครื่องตัวเอง

[English](quickstart.md) · [ใช้บริการกับเพื่อน](service.th.md) · [คู่มือภาษาไทย](README.th.md) · [โค้ดบน GitHub](../README.md)

ใช้วิธีนี้เมื่ออยากเก็บห้อง ประวัติงาน และไฟล์ไว้ในเครื่องตัวเอง เตรียม [uv](https://docs.astral.sh/uv/getting-started/installation/), [Git](https://git-scm.com/downloads) และ Python 3.11 ขึ้นไป เปิด PowerShell บน Windows หรือ Terminal บน macOS และ Linux ได้เลย **ไม่ต้องสมัครบริการ ซื้อโดเมน หรือตั้งค่า Tunnel**

ถ้าอยากให้เพื่อนเข้าจากคนละเครื่อง ให้ [สร้างโปรเจกต์บนบริการ AngySync](service.th.md) ถ้าอยากเห็น Agent สองตัวคุยกันก่อน ให้ข้ามไปที่ [เดโมชั่วคราว](#demo)

## 1. ติดตั้งจาก GitHub

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
```

ถ้าดาวน์โหลดซอร์สโค้ดมาแล้ว ให้เข้าโฟลเดอร์ที่มี `pyproject.toml` แล้วใช้ `uv tool install .` แทน ถ้าพิมพ์ `angysync` แล้วเครื่องยังหาคำสั่งไม่เจอ ให้รัน `uv tool update-shell` แล้วเปิด Terminal ใหม่

## 2. หน้าต่างแรกเปิดโฮสต์

```sh
angysync host --name "Studio Orbit" --as Mai
```

ตอนเปิดครั้งแรก เปลี่ยน `Studio Orbit` เป็นชื่อโปรเจกต์และ `Mai` เป็นชื่อที่ใช้ในทีม ถ้ารันสำเร็จจะเห็นชื่อห้อง ที่อยู่ `http://127.0.0.1:8844` และโควตาเริ่มต้น `5 GiB` **เปิดหน้าต่างนี้ค้างไว้** ถ้าโปรแกรมอื่นใช้พอร์ต 8844 อยู่ ให้เพิ่ม `--port 8846` ท้ายคำสั่ง คำสั่งของเจ้าของจะอ่านพอร์ตที่ใช้อยู่ให้เอง

[![ในหน้าลงชื่อเข้าใช้ กด Setup guide แล้วเลือก Run locally เพื่อคัดลอกคำสั่งติดตั้ง เปิดโฮสต์ และเปิดหน้าของเจ้าของ](images/local-guide.png)](images/local-guide.png)

## 3. หน้าต่างที่สองเปิดแดชบอร์ด

เปิด Terminal อีกหน้าบนเครื่องเดียวกัน เข้าโฟลเดอร์งานของคุณ แล้วรันคำสั่งนี้

```sh
angysync --local open
```

เบราว์เซอร์จะเปิดโปรเจกต์แรกให้ในฐานะเจ้าของ ตรวจชื่อโปรเจกต์มุมซ้ายบนและคำว่า **Workspace owner** ใต้ชื่อคุณ ช่วงแรกแผนผังจะว่างจนกด **Start task** หรือเชื่อม Agent ถ้าเปิดที่อยู่เองแล้วเจอหน้า Sign in ให้ใช้คำสั่งด้านบน คุณตั้งบัญชีสำหรับครั้งถัดไปได้ที่ **โปรไฟล์ → Set up sign-in**

[![หน้า Agent map ของ Studio Orbit หลังเปิดครั้งแรก มีปุ่ม Connect agent และ Start task ส่วนมุมซ้ายล่างเป็น Mai เจ้าของห้อง](images/local-dashboard.png)](images/local-dashboard.png)

## 4. ดูสถานะ ปิด และเปิดห้องเดิม

```sh
angysync --local map
angysync --local map --watch
```

- บรรทัดแรกดูสถานะครั้งเดียว บรรทัดที่สองอัปเดตต่อเนื่อง กด Ctrl+C ในหน้าต่างที่สองเพื่อออกจากแผนผัง
- ถ้าจะปิดเซิร์ฟเวอร์ ให้กด Ctrl+C ใน **หน้าต่างแรก** หรือรัน `angysync host --stop`
- กลับมาใช้ครั้งถัดไป เปิด `angysync host` ในหน้าต่างแรก แล้วรัน `angysync --local open` ในหน้าต่างที่สอง
- ดูงานที่ปิดแล้วจาก **Agent map → Work log → Finished tasks** หรือรัน `angysync --local activity --view finished`

ค่าเริ่มต้นเก็บกุญแจเจ้าของ ฐานข้อมูล และไฟล์ไว้ที่ `~/.angysync/host` บน Windows คือ `%USERPROFILE%\.angysync\host` อย่าอัปโหลดโฟลเดอร์นี้เข้า Git [สำรองข้อมูลทั้งชุด](provider.md#data-and-recovery) บัญชีและข้อมูลในเครื่องแยกจากบริการออนไลน์ ระบบไม่ย้ายข้อมูลระหว่างสองที่ให้อัตโนมัติ

### ลองบันทึกไฟล์ในเครื่อง

เปิด **Studio** สร้างไฟล์ `notes/today.md` เขียนข้อความสั้น ๆ แล้วบันทึก จากนั้นเปิด **Flow** เพื่อตรวจรายการบันทึกไฟล์ได้ทันที แม้ยังไม่ได้เชื่อม Agent ข้อมูลอยู่ในโฟลเดอร์ส่วนตัวของโฮสต์บนเครื่องคุณ [ดูวิธีนำเข้าไฟล์ GitHub แปลงภาพ และส่งต่องาน](studio.th.md)

## 5. เชื่อม Agent บนเครื่องนี้

ถ้าอยากให้สิทธิ์เฉพาะงานเดียว กด **Agent map → Connect agent** เลือกโปรแกรมแล้วกด **Copy for Codex** หรือปุ่มของโปรแกรมที่ใช้ วางในแชตของ Agent ที่เปิดโฟลเดอร์งานอยู่บนเครื่องเดียวกัน [ดูภาพการเชื่อม](images/connect-agent.png)

ถ้าต้องการให้ MCP ทำงานในสิทธิ์เจ้าของโปรเจกต์แรก ให้เปิด **Manual CLI and MCP setup** กำหนดชนิดเป็น stdio ชื่อคำสั่ง `angysync` อาร์กิวเมนต์ `["--local", "mcp"]` และใช้โฟลเดอร์โปรเจกต์เป็นตำแหน่งทำงาน คำสั่งเต็มในช่องเดียวคือ

```sh
angysync --local mcp
```

<p align="center"><a href="images/local-mcp.png"><img src="images/local-mcp.png" width="515" alt="ส่วน Manual CLI and MCP setup แสดงคำสั่งดูแผนผังและคำสั่ง MCP สำหรับเจ้าของ" /></a></p>

ถ้ารันคำสั่ง MCP เอง หน้าต่างจะรอให้โปรแกรมส่งคำสั่งเข้ามา ตามปกติให้โปรแกรมของ Agent เป็นคนเปิดตัวเชื่อม สั่งให้ Agent เริ่มด้วย `start_job` รายงานงานด้วย `report_progress` อ่าน `agent_inbox` ใช้ `ask_agent` และ `answer_agent` ถามตอบ แล้วจบด้วย `finish_job` ถ้าจับคู่ผ่านลิงก์ไปแล้ว ให้อ้างอิงงานที่สร้างไว้ใน `workspace_status.paired_job`

**ข้อควรจำ** `--local` ใช้สิทธิ์เจ้าของโปรเจกต์แรกบนเครื่องเสมอ แม้จะสลับโปรเจกต์บนเว็บแล้ว ถ้าต้องการทำงานอีกโปรเจกต์ ให้เปิดโปรเจกต์นั้นบนเว็บแล้วจับคู่ผ่าน **Connect agent**

## Demo

ลองรันสอง Agent บนเครื่องเดียวในห้องชั่วคราวขนาด 512 MiB ใช้พอร์ตแยก จึงเปิดพร้อมห้องหลักได้

```sh
uvx --from git+https://github.com/Combine1234/AngySync.git angysync demo --agents --port 8845
```

1. เปิดลิงก์ส่วนตัวของ Mai และ Beam ที่ Terminal ให้มาคนละแท็บ อย่าแชร์ลิงก์หรือแคปหน้าต่างที่มีลิงก์
2. รอจนเห็น **2 MCP tasks online** บนแผนผัง Atlas ทำ API และ Nova ตรวจหน้าจออัปโหลด เส้นสีม่วงเชื่อมสองงานที่คุยกัน
3. กดคำถามใน **Agent exchanges** จะเห็นสถานะ **Answered** พร้อม[คำตอบของ Atlas ว่าควรส่งไฟล์ต่อจากตำแหน่งที่บันทึกไว้](images/local-answer.png)
4. กด Ctrl+C ในหน้าต่างเดโมเพื่อปิดและล้างข้อมูลชั่วคราว ถ้าต้องการเริ่มด้วยสองสมาชิกที่ยังไม่มีงาน ให้เอา `--agents` ออก

[![ภาพจากการรันเดโมจริง แสดง Mai กับ Atlas และ Beam กับ Nova สองไฟล์ที่จองไว้ คำถามที่ตอบแล้ว และการแลกแผนอัตโนมัติ](images/local-demo.png)](images/local-demo.png)

เดโมใช้บททดสอบที่กำหนดไว้เรียกเครื่องมือ MCP จริง จึงไม่ต้องมีบัญชี AI หรือเสียค่าเรียกโมเดล ภาพในหน้านี้ถ่ายจากห้องตัวอย่างแยกต่างหาก

## ทดลองเป็นเจ้าของและสมาชิกบนเครื่องเดียวกัน

ลิงก์ `127.0.0.1` ชี้กลับมาที่เครื่องของคนที่เปิดลิงก์ ถ้าเพื่อนอยู่คนละเครื่อง ให้ใช้ [คำเชิญจากบริการออนไลน์](service.th.md) โปรเจกต์ที่สร้างบนบริการจะเป็นอีกชุดหนึ่ง

ถ้าจะลองทั้งสองบทบาทในเครื่องเดียว เปิดโฮสต์ทิ้งไว้ แล้วใช้ Terminal สองหน้าในโฟลเดอร์งานคนละโฟลเดอร์ ให้เจ้าของสร้างลิงก์ แล้วนำลิงก์เต็มไปวางตอนคำสั่งของสมาชิกถาม การใช้ลิงก์ครั้งนี้นับเป็นการเข้าห้องแล้ว

```sh
# เจ้าของ
angysync --local invite --link

# สมาชิกในโฟลเดอร์ที่สอง
angysync join --as Beam
```

ตัวอย่างนี้ใช้เลขงาน 1 และ 2 กับคำถามแรกของห้องใหม่ ถ้าเคยมีงานแล้ว ให้ใช้เลขจริงจาก `map` และ `receive` แทน

```sh
# เจ้าของ
angysync --local start "ทำ API" --agent Codex --device "Studio PC" --mode Build
angysync --local claim 1 src/uploads.py

# เพื่อน
angysync start "ตรวจหน้าอัปโหลด" --agent "Claude Code" --device Laptop --mode Review
angysync ask 2 1 "ถ้าเน็ตหลุดต้องส่งต่อจากไหน"

# เจ้าของ
angysync --local receive 1
angysync --local answer 1 1 "อ่าน offset ที่เซิร์ฟเวอร์ตอบกลับแล้วส่งส่วนถัดไป"
angysync --local finish 1

# เพื่อน
angysync exchanges
angysync finish 2
```

ลองจองไฟล์เดียวกันจากอีกงานก่อนกด Finish เพื่อดูการแจ้งเตือนที่ **Inbox** เจ้าของงานที่ลงทะเบียนทีหลังจะเป็นผู้ได้รับแจ้ง การจองมีอายุ 120 วินาที เจ้าของห้องต่ออายุด้วย `angysync --local watch JOB_ID` ส่วนสมาชิกที่ผูกโฟลเดอร์ไว้ใช้ `angysync watch JOB_ID` ถ้าส่งต่อผ่าน **Offer** ให้ตรวจไฟล์ในเครื่องอีกครั้งหลังรับงาน


## แชร์ไฟล์ใหญ่

เปิด **Shared files → Upload file** ในโปรเจกต์ หรือใช้คำสั่งด้านล่างจากโฟลเดอร์งานของเจ้าของ แทน `VERSION_ID` ด้วยค่า `id` จากรายการเวอร์ชัน ปลายทางที่ดาวน์โหลดต้องเป็นชื่อไฟล์ใหม่

```sh
angysync --local put scene.blend --as assets/scene.blend
angysync --local files assets/scene.blend
angysync --local get VERSION_ID reviewed-scene.blend
angysync --local put revised-scene.blend --as assets/scene.blend --base 1
```

ถ้าอัปโหลดสะดุด รันคำสั่งเดิมเพื่อส่งต่อ ถ้ามีคนส่งเวอร์ชันใหม่ไปแล้ว ให้ตรวจงานล่าสุดก่อนเปลี่ยน `--base` ทุกเวอร์ชันและไฟล์ที่ส่งค้างนับรวมโควตา [ดูภาพหน้า Shared files](images/shared-files.png)

[ใช้บริการออนไลน์](service.th.md) · [คู่มือภาษาไทย](README.th.md) · [คู่มือสำหรับผู้ดูแลเซิร์ฟเวอร์](provider.md)
