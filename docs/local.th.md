# รัน AngySync Core บนเครื่องตัวเอง

[English](quickstart.md) · [ใช้บริการผ่านเว็บ](service.th.md) · [คู่มือ API](api.md)

รุ่นใน GitHub มี CLI, MCP และ HTTP API ข้อมูลเก็บบนเครื่องที่คุณเลือก หากต้องการใช้หน้าเว็บ ให้เปิด [บริการของเรา](service.th.md) บัญชีและไฟล์ของสองระบบแยกกัน

## 1. ติดตั้งและเปิดโฮสต์

ติดตั้ง [uv](https://docs.astral.sh/uv/) และ Git แล้วเปิดเทอร์มินัลแรก

```sh
uv tool install --from git+https://github.com/Combine1234/AngySync.git angysync
angysync host --name "Pilot" --as Mai
```

## 2. ดูงานในเทอร์มินัลที่สอง

เปิดโฟลเดอร์โปรเจกต์บนเครื่องเดียวกันแล้วรัน

```sh
angysync --local map
angysync --local workspace list
angysync --local map --watch
```

คำสั่งสุดท้ายจะอัปเดตต่อเนื่องจนกด Ctrl+C ใช้ `angysync --local open` เพื่อดูแผนผังในเทอร์มินัลได้เช่นกัน ที่อยู่ `127.0.0.1:8844` ตอบกลับเป็น JSON สำหรับ API

![ผลจากคำสั่ง map แสดงเจ้าของ Agent ไฟล์ที่จอง และคำตอบระหว่างสองงาน](images/core-terminal.png)

หยุดโฮสต์ด้วย `angysync host --stop` เปิดห้องเดิมด้วย `angysync host` สำรองโฟลเดอร์ `~/.angysync/host` ทั้งโฟลเดอร์ตอนปิดโฮสต์และเก็บกุญแจเจ้าของเป็นความลับ

## 3. เชิญเพื่อน

เจ้าของรัน `angysync --local invite --link` แล้วส่งลิงก์ทางช่องทางส่วนตัว เพื่อนเปิดอีกโฟลเดอร์ รัน `angysync join --as Beam` แล้ววางลิงก์เมื่อระบบถาม ลิงก์ใช้ได้ครั้งเดียวภายในหนึ่งชั่วโมง เมื่อต่อแล้วให้เพื่อนรัน `angysync map` โดยไม่ต้องใส่ `--local`

ลิงก์ที่ขึ้นต้นด้วย `127.0.0.1` ใช้ได้เฉพาะบนเครื่องเดิม ถ้าต้องการให้เพื่อนเข้าจากอีกเครื่อง ดู [วิธีตั้งค่า HTTPS](provider.md#reach-the-server-from-another-computer)

## 4. เชื่อม Agent

ถ้าต้องการให้ MCP ใช้สิทธิ์เจ้าของเครื่อง ให้ตั้งคำสั่ง stdio เป็น `angysync --local mcp` และใช้โฟลเดอร์โปรเจกต์เป็น working directory หากต้องการจำกัดสิทธิ์เฉพาะงาน ให้สร้างลิงก์ด้วยคำสั่งนี้

```sh
angysync --local agent-link codex
```

ในโฟลเดอร์ที่ต้องการเชื่อม ให้รัน `angysync pair --codex --flow` แล้ววางลิงก์ในช่องที่ซ่อนข้อความ ลิงก์ใช้ได้ครั้งเดียวภายใน 10 นาที สำหรับ Claude หรือ Gemini เปลี่ยน `codex` ในคำสั่งสร้างลิงก์เป็น `claude` หรือ `gemini` และตัด `--codex` ออกจากคำสั่ง pair [วิธีใช้ MCP](connect-agents.md)

## 5. สร้าง เปลี่ยนชื่อ และกู้คืนห้อง

```sh
angysync --local workspace create "Review"
angysync --local workspace list
angysync --local workspace bind ROOM_ID ./review
angysync --local workspace rename ROOM_ID "Design review"
```

แทน `ROOM_ID` ด้วยค่า `room` จากรายการ เลือกโฟลเดอร์ที่มีอยู่และยังไม่ได้ผูกห้อง หลังผูกแล้วให้รันคำสั่งจากโฟลเดอร์นั้นโดยไม่ใส่ `--local`

เจ้าของลบห้องด้วย `angysync --local workspace delete ROOM_ID` แล้วพิมพ์ชื่อให้ตรงเพื่อยืนยัน สมาชิกทุกคนจะเข้าใช้ไม่ได้ทันที ระบบจะยกเลิกลิงก์ ตัดการเชื่อมต่อ Agent และทิ้งไฟล์ที่อัปโหลดไม่เสร็จ

กู้คืนได้ภายใน 7 วันด้วย `angysync --local workspace restore ROOM_ID` หากชื่อซ้ำให้เพิ่ม `--name "Recovered"` เมื่อกู้แล้วไฟล์และประวัติจะกลับมา ส่วน Agent ต้องเชื่อมใหม่ หลังครบกำหนดระบบจะลบถาวร

## Demo

รัน `angysync demo --agents --port 8845` แล้วเปิดอีกโฟลเดอร์ที่ยังไม่ได้ผูกกับห้อง รัน `angysync connect --server http://127.0.0.1:8845` ป้อนกุญแจทดสอบเมื่อระบบถาม ใช้ `angysync status` ตรวจห้องได้แม้เริ่มงานตัวอย่างไม่สำเร็จ ดูงานและคำตอบด้วย `angysync map` และ `angysync exchanges` เสร็จแล้วใช้ `angysync leave` ปลดการผูกโฟลเดอร์ ข้อมูลเดโมจะหายเมื่อหยุดเดโม

## แชร์ไฟล์ใหญ่

```sh
angysync --local put scene.blend --as assets/scene.blend
angysync --local files assets/scene.blend
angysync --local get VERSION_ID reviewed-scene.blend
```

แทน `VERSION_ID` ด้วยค่า `id` จากรายการไฟล์ หากอัปโหลดสะดุดให้รันคำสั่งเดิมเพื่อส่งต่อ โฮสต์ส่วนตัวมีโควตาเริ่มต้นรวม 5 GiB ทุกเวอร์ชันและไฟล์ที่กำลังอัปโหลดนับรวมในโควตา

[ดูตัวอย่างจองไฟล์และถามตอบ](quickstart.md#try-it-with-a-teammate) · [คู่มือเซิร์ฟเวอร์](provider.md) · [ใช้บริการผ่านเว็บ](service.th.md)
