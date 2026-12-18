# Phương án UI nhất quán + Agent Cursors cho mọi T3Lab MCP

> Cùng một file trong 5 repo: `t3lab_mcp-revit`, `t3lab_mcp-cad`, `t3lab_mcp-sketchup`, `t3lab_mcp-archicad`, `t3lab_mcp-tekla`.
> Sửa ở một repo thì chép sang 4 repo còn lại trong cùng đợt. Chuẩn gốc: Agent Cursors của **t3lab-revit-api**
> (`T3Lab.extension/lib/core/agent_cursors.py`, `agent_cursors_overlay.py`, commit "HUD: list every file, scroll back
> through earlier steps", 2026-12-02).

## 1. Mục tiêu

1. Mỗi app (Revit, AutoCAD, SketchUp, Archicad, Tekla Structures) có MCP riêng nhưng **nhìn và nói giống nhau**: cùng bảng màu, cùng chữ,
   cùng thứ tự trên thanh Agent Cursors, cùng mã lỗi.
2. Người dùng **cuộn lại được toàn bộ action** của AI (không chỉ 3–6 bước cuối) và thấy **mọi file AI đang làm**, kể cả
   file mở trên nền (không có cửa sổ), file export / import / publish.
3. Một cửa sổ chung — **T3Lab Agent Bar** — xem được tất cả app cùng lúc, kể cả Archicad và Tekla (không có thanh trong app).
4. Một version cho mọi MCP: **1.2.4** (2026-12-07: các repo MCP gộp lịch sử về một bản 1.0.0; 2026-12-12: 1.1.0, tier mặc định `trusted`; 2026-12-18: 1.2.0, MCP Connection, ribbon 3 nút, nút Update; 2026-12-18: 1.2.1, sửa UI (nút neo đáy, tiêu đề một lần, theme đổi ngay, icon T3Lab•); 2026-12-18: 1.2.2, giữ chữ Agent Cursors ở Archicad / Tekla / SketchUp, viền + bóng cho thẻ Revit; 2026-12-18: 1.2.3, nút bo tròn mượt, icon mực + cam; 2026-12-18: 1.2.4, nút Update không cần đóng app (bấm Update rồi mở lại), icon trên Agent Bar; t3lab-revit-api giữ version riêng).

## 2. Năm MCP

| | Revit MCP | CAD MCP | SketchUp MCP | Archicad MCP | Tekla MCP |
|---|---|---|---|---|---|
| Server name | `t3lab-revit-mcp` | `t3lab-cad-mcp` | `t3lab-sketchup-mcp` | `t3lab-archicad-mcp` | `t3lab-tekla-mcp` |
| Trong app | Add-in C# (Loader + Core) | Add-in C# (bundle) | Extension Ruby | — (JSON API có sẵn của Archicad + Tapir) | Agent `T3LabTekla.exe` cạnh Tekla (Open API, ngoài process) |
| Cổng | 48910–48918 | 48900–48908 | 48920–48928 | 19723–19743 (của Archicad) | 48930–48938 |
| Dữ liệu | `%APPDATA%\T3LabRevit` | `%APPDATA%\T3LabCAD` | `%APPDATA%\T3LabSketchUp` | `%APPDATA%\T3LabArchicad` | `%APPDATA%\T3LabTekla` |
| Biến môi trường | `T3LABREVIT_*` | `T3LABCAD_*` | `T3LABSKETCHUP_*` | `T3LABARCHICAD_*` | `T3LABTEKLA_*` |
| Thanh Agent Cursors | HUD WPF nổi | Palette AutoCAD | HtmlDialog | T3Lab Agent Bar | T3Lab Agent Bar |
| Hàng đợi nhiều AI | `Conductor.cs` | `Conductor.cs` | `conductor.rb` (cùng luật) | khoá file `slot.lock` | `Conductor.cs` (trong agent) |
| Show on model | con trỏ + khung trên view | transient graphics | Overlay (SketchUp 2023+) | `highlight_elements` (Tapir) | `select_objects` |
| Mã "bận" | `revit_busy` | `autocad_busy` | `sketchup_busy` | `archicad_busy` | `tekla_busy` |

t3lab-revit-api (pyRevit, server `t3lab-revit`, cổng 48884–48894, `%APPDATA%\T3LabAI`) là chuẩn tham chiếu và chạy song song.

## 3. Thứ dùng chung (đổi cùng nhau)

| Thứ | File | Ghi chú |
|---|---|---|
| Bảng màu sáng / tối, màu action, màu agent, chữ | `T3Style.cs` (Revit, CAD — giống hệt nhau trừ namespace), `t3style.rb` + `ui/agent_bar.html` (SketchUp), `PAPER/NIGHT/ACTIONS` trong `t3lab_agent_bar.py`, `PAPER/NIGHT` trong `t3lab_mcp_settings.py` | T3 Lattice của T3Lab Harness (`design/design-system/tokens.css`): sáng = Paper, tối = Night; nút chính mực đen / trắng, focus cyan. Action: create xanh lá, modify xanh dương, delete đỏ, view tím, file cyan, code vàng, read xám. Agent theo vai trò như harness: app AI bên ngoài cam `#D2681A` (data-5), T3Lab Harness cyan, không tên xám; agent thứ hai cùng lúc lấy màu dự phòng (xanh dương, tím, hồng, xanh lá, vàng), hai agent không bao giờ cùng màu (`T3Style.Distinct`). Cam thương hiệu `#EA680C` chỉ còn ở chấm của chữ T3Lab (wordmark) trên header thanh |
| Số dòng | `FeedSize 30 · FeedShown 6 · FilesMax 30 · FilesShown 5 · AgentRows 3` | Agent Bar: `HISTORY_MAX 500`, `FILES_MAX 60`, `FEED_SHOWN 8` (cửa sổ tổng) |
| Khung bridge | `bridge/t3lab_<host>_bridge.py` | `--agent --tier --deny --lane --queue-wait --audit` (mặc định lấy từ `settings.json` của MCP Connection, cờ / biến thắng); CLI `status tools help call cursors bar connect settings update verify` (+ `reload` ở Revit / CAD) |
| Khối activity | đoạn `# activity (T3Lab Agent Bar)` trong mỗi bridge | Giống hệt nhau; chỉ khác hằng `HOST` |
| T3Lab Agent Bar | `bridge/t3lab_agent_bar.py` | Giống hệt nhau ở 5 repo |
| Con trỏ trên model: số đo + luật xếp nhãn | `T3Style.cs` + `CursorLayout.cs` (Revit, CAD), `t3style.rb` (SketchUp), hằng + `cursor_layout()` trong `t3lab_agent_bar.py`; `tests/cursor_layout_cases.json` + `tests/test_cursor_layout.py` (+ `.rb` ở SketchUp, `CursorLayoutCases` trong `tests/preview_test` ở Revit / CAD) | Ba ngôn ngữ, một bộ luật, một fixture: đổi một chỗ thì đổi cả ba và chạy lại test (§8) |
| MCP Connection | `bridge/t3lab_mcp_settings.py`, `tests/test_settings.py` | Giống hệt nhau ở 5 repo. Bản gọn MCP Control của T3Lab Lite: tab Connect (Connect all / Check again / Remove all / Details / Copy config + Show) + Settings (tier, deny, queue wait, audit, pause ở Archicad / Tekla, autostart ở Revit / AutoCAD). Mở từ nút ribbon **MCP Connection** (trước đây tên Settings; Revit, AutoCAD lệnh `T3MCPSETTINGS`), menu Extensions › T3Lab MCP › MCP Connection (SketchUp), nút **MCP Connection** của Agent Bar, `bridge.py settings`. Không có tool MCP: chỉ người dùng |
| Update | `bridge/t3lab_update.py`, `tests/test_update.py` | Giống hệt nhau ở 5 repo. Nút thứ ba (ribbon Revit / AutoCAD, toolbar SketchUp, chân Agent Bar, `bridge.py update`): có bản mới trên GitHub thì hỏi *Update to X.Y.Z? (installed A.B.C)*, chỉ khi bấm Yes mới tải (kiểm tên asset theo `release.yml`, host github.com / *.githubusercontent.com, SHA-256) và chạy installer cho user hiện tại; không có bản mới / 404 / offline thì reload MCP server |
| Mã lỗi | `{error_code, message, retryable, nothing_ran, hint}` | `<host>_busy`, `paused_by_user`, `tier_denied`, `tool_denied`, `<host>_not_running`, `timeout`, `bridge_error` (+ `tapir_missing` ở Archicad) |
| Icon | Mực + gradient cam T3Lab (anh chốt 18/12: "MÀU CAM"; MCP Connection = 2 khối + 1 nút nối qua vòng rỗng, 1 nút cam cắm vào), PNG sáng / tối: `mcp-cursors` (Agent Cursors), `mcp-settings` (MCP Connection), `mcp-reload` (Update) | `T3Icons.cs` + `Icons/*.png` nhúng (Revit, CAD), `icons/mcp_*.png` (SketchUp). Ribbon / toolbar chỉ 3 nút, theo thứ tự: Agent Cursors, MCP Connection, Update |
| Theme | `theme` trong `settings.json` (`auto` / `night` / `paper`, mặc định `auto`) | `auto` theo theme của app: add-in ghi `dark` / `light` vào `<data folder>\host_theme` khi app chạy và xoá khi app đóng (Revit 2024+ qua UIThemeManager, Revit cũ = light; AutoCAD qua `COLORTHEME`, theo dõi khi đổi; SketchUp Windows = light). Không có app nào nói (Archicad, Tekla, SketchUp Mac, app chưa mở) → Night. MCP Connection và Agent Bar đọc cùng file; chọn Theme là đổi và lưu ngay (không cần Save), các thanh trong app theo sau vài giây; nút Dark / Light của Agent Bar ghi đè đến khi đóng thanh |

## 4. Thanh Agent Cursors trong app — bố cục chuẩn

Từ trên xuống (cùng thứ tự, cùng chữ ở Revit HUD, AutoCAD palette, SketchUp dialog):

Khung: HUD Revit là cửa sổ WPF trong suốt, Windows không vẽ viền hay bóng, nên thẻ tự có viền 1 px (`#D9D9DE` Paper,
`#34343A` Night), bo 12 và bóng mờ (blur 16, lệch 3 px xuống). Palette AutoCAD, dialog SketchUp và T3Lab Agent Bar
dùng khung của app / Windows.

1. **Header**: chữ T3Lab (wordmark, chấm cam là chỗ cam duy nhất) · `Agent Cursors` · nút đóng tròn xám.
2. **Card mỗi agent** (tối đa 3; thẻ đặc, không viền, bo 10): dart màu agent, tên, chấm + trạng thái (`Working 8 s`,
   `Thinking ···`, `Waiting for Revit`, `In line · 1 ahead`, `Paused by you`, `Idle`), goal, `Step 2 of 4` + `12 calls · 4 changes`,
   vạch tiến độ 3 px + tasks (`✓` xong, `●` đang làm, `○` chưa), dòng "đang chạy": chấm màu action · động từ · **đối tượng**.
3. Ghi chú Paused (khi pause).
4. **Recent** (chữ thường đầu câu) — `24 steps` bên phải. Mỗi dòng: `✓ ✕ ⏸ –` · chấm màu action · caption ·
   `Agent · 12 s`; dòng hai = `3 changed · 1.2 s` hoặc lỗi (đỏ).
5. **Files** — số file bên phải. Mỗi dòng: tên file (đậm = file đang active) · viên `background` xám · `3 calls · 12 s`
   · chấm màu từng agent đã đụng file.
6. Công tắc (switch, cyan khi bật): Show on model / drawing · Follow.
7. Viên thuốc xám: Pause / Resume · Select n · Replay · Clear. Footer `© Copyright by T3Lab` (SketchUp, Agent Bar).

### Cuộn lịch sử (yêu cầu 2026-12-02)

- RECENT giữ **30** bước (`FeedSize`), hiện **6** dòng (`FeedShown`), còn lại **cuộn** — thanh không cao thêm.
- FILES giữ **30** file (`FilesMax`), hiện **5** dòng (`FilesShown`), còn lại cuộn.
- **Giữ vị trí cuộn**: khi người dùng đã cuộn lùi và có bước mới chèn lên đầu, offset tăng đúng chiều cao các dòng mới
  để các dòng đang xem đứng yên (Revit: `ScrollViewer.ScrollToVerticalOffset`, CAD: `AutoScrollPosition`, SketchUp / Agent
  Bar: `scrollTop`). Bước được nhận diện bằng `agent | caption | thời điểm`.
- Palette AutoCAD là canvas tự vẽ, docked: cả palette cuộn (RECENT + FILES vẽ đủ), không lồng scroller.
- Clear xoá RECENT, FILES, goals và danh sách đã sửa.

### "File" và "background" theo app

| App | FILES gồm | `background` khi |
|---|---|---|
| Revit | model mỗi call chạy trong (`revit_document`) | model mở không cửa sổ (`manage_document background=true`) |
| AutoCAD | bản vẽ mỗi call chạy trong (`autocad_document`) | bản vẽ mở trên nền (`open_document background=true`) |
| SketchUp | model đang mở + file export / import / component / texture mà call dùng | không phải model trong cửa sổ |
| Archicad (Agent Bar) | file / thư mục trong tham số (publish, path...) | luôn (Archicad chỉ có một project mở) |
| Tekla (Agent Bar) | file trong tham số (report...) | luôn (Tekla chỉ có một model mở) |

## 5. T3Lab Agent Bar — một cửa sổ cho mọi MCP

`python -I %APPDATA%\T3Lab<Host>\bridge.py bar` (bridge nào cũng mở được cùng một cửa sổ).

**Nguồn**: mỗi bridge ghi `%APPDATA%\T3Lab<Host>\activity.jsonl`, hai dòng mỗi call:

```json
{"ts": 1764680000.12, "host": "SketchUp", "phase": "start", "call": "4312-7", "session": "4312", "agent": "claude-ai",
 "tool": "export_model", "title": "Export model", "kind": "file", "file": "house.dae", "path": "C:/out/house.dae", "background": true}
{"ts": 1764680001.40, "host": "SketchUp", "phase": "end", "call": "4312-7", ..., "ok": true, "error_code": null, "s": 1.28}
```

- **Không bao giờ ghi giá trị tham số** (dữ liệu bản vẽ, text của người dùng) — chỉ tên tool, tên / đường dẫn file, thời gian.
- `kind` = màu action (`read create modify delete file view code`), suy từ tên tool + `readOnlyHint`.
- Quá 512 KB → đổi tên thành `activity.1.jsonl`, ghi file mới. `--audit=0` tắt cả audit lẫn activity.
- Archicad và Tekla ghi thêm dòng `phase: "narrate"` (goal / tasks) vì không có thanh trong app.

**Cửa sổ** (tkinter, stdlib; cùng kiểu với thanh trong app, §4): header wordmark + `Agent Cursors` + `N agents · Working` + nút đóng tròn (giữ chữ ở Archicad,
Tekla, SketchUp; riêng palette AutoCAD chỉ để ở caption; icon T3Lab• theo theme; hàng nút neo đáy, thu nhỏ vẫn còn); tab lọc dạng viên thuốc **All · Revit · AutoCAD · SketchUp · Archicad · Tekla**; **card mỗi agent** (thay NOW: dart,
trạng thái `Working 8 s` / `Thinking` / `Waiting` / `Paused by you` / `Failed`, `calls · changes · app`, bước đang chạy; `--dump`
có thêm `cards`); **Recent** (500 bước, 8 dòng hiện, cuộn, giữ vị trí); **Files** (60 file, 5 dòng hiện,
cuộn; viên `background`, chấm agent; double-click mở thư mục); theme theo MCP Connection (mục Theme ở §3), công tắc Dark ghi đè, công tắc **Show on model** (Archicad, Tekla: file
`show_on_model.off`, §8), **MCP Connection** và **Update** (hàng riêng ở chân thanh, cùng thứ tự với ribbon), Clear (chỉ ẩn, không xoá
log), **Pause / Resume Archicad** và **Pause / Resume Tekla** (file `%APPDATA%\T3LabArchicad\paused`, `%APPDATA%\T3LabTekla\paused`; `NO_BAR`). Call có start mà 15 phút chưa end hiện `?` (lost).

## 6. Lộ trình

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| P1 | SketchUp MCP + Archicad MCP mới; Revit / CAD: RECENT cuộn 30 bước + FILES; activity log + Agent Bar ở 4 bridge; version 3.0.0 (nay 1.0.0) | **Xong** — cần kiểm chứng trong từng app (mục 7) |
| P2 | t3lab-revit-api (pyRevit) ghi `%APPDATA%\T3LabAI\activity.jsonl` cùng schema → Agent Bar thấy cả T3Lab pyRevit; thêm `("Revit (T3Lab)", "T3LabAI")` vào `HOSTS` | Đề xuất |
| P3 | Agent Bar hiện goal / tasks của mọi app (Revit / CAD / SketchUp ghi dòng `narrate` như Archicad) | Đề xuất |
| P4 | MCP Control (t3lab-revit-api, T3LabLite) cài / kết nối `T3LabSketchUp.zip`, `T3LabArchicad.zip`, `T3LabTekla.zip` như `T3LabCAD.zip` | Xong (2026-12-07) — cần kiểm chứng trong Revit |
| P4b | Tekla MCP (agent Open API 2023–2026) + T3Lab Harness catalogue `t3lab-tekla`; mọi MCP về **1.0.0** | Xong (2026-12-07) — cần kiểm chứng trong Tekla |
| P5 | Archicad: palette trong app (add-on C++ nhỏ hoặc Tapir) + con trỏ trên view; Pause ngay trong Archicad | Đề xuất |
| P6 | Một Conductor xuyên app (khoá máy) khi nhiều app cùng mở và tài nguyên máy hạn chế | Cân nhắc |

## 7. Kiểm chứng (NEEDS VERIFICATION trong app thật)

CI chỉ chạy được bridge với mock / API giả lập; C# đã compile cho mọi version (Revit 2022–2027, AutoCAD R24–R26).

- [ ] Revit: HUD — RECENT cuộn bằng con lăn khi HUD không active (WS_EX_NOACTIVATE), giữ vị trí khi có bước mới; FILES hiện model mở nền với nhãn `background`; 100 % và 150 % DPI.
- [ ] AutoCAD: palette — cuộn cả palette, giữ vị trí; FILES với `open_document background=true`; theme sáng / tối.
- [ ] SketchUp 2021 / 2024 / 2026: extension nạp, server lên cổng 48920, toolbar + bar; `create_box`, `export_model`; Undo một bước; Overlay (2023+).
- [ ] Archicad 26 / 27 / 28 + Tapir: `get_status`, `query_elements`, `move_elements`, `publish_set`; tên lệnh Tapir khớp bản đang cài.
- [ ] Tekla Structures 2023 / 2024 / 2025 / 2026: bridge tự chạy agent đúng version, `get_status`, `query_objects`, `create_beam`, `create_bolts`, `move_objects`, Undo, `create_report`; Pause Tekla trên Agent Bar.
- [ ] Agent Bar trên Windows: mở bằng `bridge.py bar`, tab lọc, cuộn, double-click mở thư mục, Pause Archicad / Tekla; wordmark vẽ bằng polygon (lỗ chữ a / b) nét ở 100 / 150 % DPI; công tắc Show on model.
- [ ] Con trỏ mới (§8) — từng mục "Cần kiểm chứng" trong bảng §8.4.

## 8. Con trỏ trên model — thiết kế 2026-12-17

Duyệt 2026-12-17 (mockup `mcp-addin-cursor/1-cursor-tren-model.png`, `2-trang-thai-nhan.png`, `3-thanh-agent-cursors.png`).
Số đo là px màn hình ở 100 %; mỗi app nhân với tỉ lệ DPI của nó. Hằng nằm ở `T3Style` (C#), `T3Style` (Ruby) và đầu
`t3lab_agent_bar.py` — cùng tên, cùng giá trị.

### 8.1 Hình

- **Con trỏ**: dart đặc 13 × 13, `M0,0 L13,5.2 L6.6,6.6 L5.2,13 Z`, không viền, màu vai trò của agent (app ngoài cam
  `#D2681A`, T3Lab Harness cyan, agent thứ hai màu dự phòng; không bao giờ đỏ hay cam tín hiệu). Trên canvas tối dùng giá trị
  Night (`T3Style.OnCanvas`).
- **Nhãn**: một viên thuốc, ngược màu canvas — canvas tối: nền `#F4F4F5`, tên `#0A0A0A`, caption `#52525B`; canvas sáng: nền
  `#0A0A0A`, tên `#ECECEF`, caption `#A1A1AA`. Cao `LabelH 19`, đệm `LabelPadX 9`, chữ `LabelFont 11`, tên đậm vừa rồi caption
  cách `CaptionGap 6`. Đặt ở `(+14, +12)` so với mũi dart.
- **Trạng thái nhãn** (`T3Style.CursorState`):

  | Trạng thái | Đầu nhãn | Caption |
  |---|---|---|
  | Working | chấm màu action | việc đang làm (`Create wall`) |
  | Thinking | — | `Thinking ···` |
  | Done | `✓` xanh lá | `Created 3` / `Plan done` |
  | Failed | `✕` đỏ | `Failed: <lý do>` |
  | Waiting | chấm vàng | `Waiting for Revit 8 s` / `In line · 1 ahead` |
  | Paused | chấm vàng | `Paused by you` |
  | Idle | — | (chỉ tên, mờ dần) |

- **Khung đối tượng**: nét `BoxStroke 1.5` màu action (create xanh lá, modify xanh dương, delete đỏ **nét đứt**), nền
  khoảng 8 % (`BoxFill 0x14`), đệm `BoxPad 4`; nhãn khung là viên thuốc ngược màu với chấm action (`Created`, `Changed`,
  `Deleted`), tối đa 4 nhãn, chỉ khi khung ≥ 14 px trên màn hình.

### 8.2 Cử chỉ (nhẹ: timer của app, tối đa `MaxFps 30`, không có gì chuyển động thì timer dừng)

| Cử chỉ | Hằng | Ghi chú |
|---|---|---|
| Trượt tới đối tượng, ease-in-out | `GlideMs 650` (một chặng ngắn `HopMs 380`) | đường hơi cong, không nhảy cóc |
| Vẽ theo (tường, đường, cạnh mới) | `DrawPxPerMs 0.9` | dart chạy dọc đối tượng vừa tạo, để lại vệt mảnh màu action |
| Vòng nhấn khi tới nơi | `PulseMs 450`, bán kính 3 → 18 px | một vòng, mờ dần |
| Nháy khung | `HighlightMs 700` | nền khung sáng lên rồi về 8 % |
| Giữ khung / kết quả | `BoxHoldS 3.5`, `ResultS 2.5` | Done / Failed về Thinking rồi Idle |
| Mờ khi rảnh | `IdleFadeS 6` → độ mờ `IdleOpacity 0.45`; ẩn sau `IdleHideS 30` | |
| Không đè nhau, chỗ cố định | mỗi agent một `slot` theo thứ tự đến | thứ tự xếp nhãn luôn theo slot, nhãn không nhảy chỗ khi agent khác tới |

### 8.3 Thu nhỏ (zoom out)

Dart và nhãn **giữ kích thước màn hình** khi zoom. Nhãn gọn lại theo kích thước đối tượng đang làm trên màn hình
(`CursorLayout.LevelFor`):

| Đối tượng trên màn hình | Nhãn |
|---|---|
| ≥ `FullLabelMinPx 48` (hoặc không biết) | tên + caption |
| ≥ `NameLabelMinPx 14` | chỉ tên |
| nhỏ hơn | chỉ chữ cái đầu trong vòng tròn (`C`, `T`) |

Mũi dart cách nhau < `ClusterPx 28` px thành một nhóm (so với agent đầu nhóm theo slot); dart trong nhóm xoè `FanPx 7` px.
Nhóm 2–3 agent đều ở mức đầy đủ → **nhãn xếp chồng** (cách `StackGap 3`); còn lại → **chip** `3 agents` kèm một chấm màu mỗi
agent. Chỗ đặt nhãn thử lần lượt phải-dưới, phải-trên, trái-dưới, trái-trên, trong khung nhìn và không đè nhãn đã đặt; nhãn
chữ cái đầu / chip không có chỗ thì xuống / lên tối đa `ForceRows 6` hàng. Luật này là `CursorLayout.Arrange` (C#),
`T3Style.layout` (Ruby), `cursor_layout()` (Python), kiểm bằng cùng fixture `tests/cursor_layout_cases.json`.

### 8.4 Theo từng app

| App | Bình thường | Thu nhỏ | Cử chỉ | Giới hạn | Cần kiểm chứng |
|---|---|---|---|---|---|
| **Revit** | Overlay WPF trong suốt trên view (luồng STA riêng): dart, nhãn đủ thiết kế, khung + nhãn khung; canvas tối / sáng theo `BackgroundColor` của Revit | đủ 3 mức + chip / xếp chồng | trượt, vẽ theo + vệt, vòng nhấn, nháy khung, mờ, `DesiredFrameRate = 30` | vị trí và mức nhãn tính lúc mỗi bước chạy (API Revit chỉ chạy trên luồng của Revit, không có sự kiện zoom): pan / zoom / xoay giữa hai bước thì con trỏ đứng yên tới bước kế tiếp | tốc độ overlay khi nhiều agent; `Application.BackgroundColor` theo version; DPI 150 % |
| **AutoCAD** | Transient `DirectTopmost`: dart = 2 Solid, nhãn = MText có `BackgroundFill` (nền chữ nhật, không bo, không alpha), caption màu ACI gần nhất; canvas tối / sáng theo màu nền model / layout trong Options | đủ 3 mức + chip / xếp chồng; tính lại khi `VIEWSIZE` / `SCREENSIZE` đổi > 2 % | trượt, vẽ theo + vệt (Line), vòng nhấn (Circle), nháy khung (polyline dày rồi mỏng), mờ = trộn 55 % vào màu nền; timer 33 ms khi chuyển động, 250 ms khi đứng | MText không bo góc, không trong suốt; bề rộng nhãn ước lượng `CharPx 6.2`; giả định view mặt bằng, không xoay (DCS) | khoảng cách `\~` và nền MText với text style của bản vẽ; màu ACI của caption; đọc `Preferences` qua `dynamic` trên net8; view có twist |
| **SketchUp** | `Sketchup::Overlay` (2023+) vẽ `draw2d`: viên thuốc bo tròn (GL_POLYGON), `draw_text` + `text_bounds`; canvas theo `rendering_options['BackgroundColor']`; nhân `UI.scale_factor` | đủ 3 mức + chip / xếp chồng (layout mỗi frame) | trượt, vẽ theo cạnh mới + vệt, vòng nhấn, nháy khung, alpha khi rảnh; `UI.start_timer` 1/30 s chỉ khi chuyển động | SketchUp < 2023 không có Overlay: chỉ thanh + chọn; `draw_text` không chọn được đậm vừa | cỡ / căn dọc `draw_text` trên Windows và Mac; alpha trong `draw2d`; hiệu năng model lớn |
| **Archicad** | **Không có con trỏ**: bridge chỉ nói chuyện qua JSON API + Tapir, không có overlay để vẽ. Thay vào đó **Show on model**: sau bước tạo / sửa thành công, phần tử đổi màu action (Tapir `HighlightElements`, không đổi model, không thêm undo) trong `BoxHoldS 3.5` s rồi xoá; thanh = T3Lab Agent Bar | không áp dụng (màu đi theo phần tử, không có nhãn) | chỉ "sáng lên rồi tắt" | không nhãn, không trượt, không nhiều agent cùng lúc trên model; `highlight_elements` của AI không bị xoá nhầm (đếm thế hệ); xoá chờ Archicad rảnh (thử lại 5 lần) | Tapir chấp nhận `HighlightElements` không có `nonHighlightedColor` (phần còn lại giữ màu); xoá bằng danh sách rỗng; Archicad 26 / 27 / 28 |
| **Tekla** | **Không có con trỏ** (agent là exe ngoài, Open API không có overlay vẽ liên tục). **Show on model**: sau bước Write đã commit, đối tượng đổi màu action (`ModelObjectVisualization.SetTemporaryState`) + một dòng chữ tạm `Claude · Created 2` ở đỉnh đối tượng đầu (`GraphicsDrawer.DrawText`), xoá sau 3.5 s trong slot của Tekla | không áp dụng | chỉ "sáng lên rồi tắt" | chữ của `GraphicsDrawer` là đồ hoạ tạm, mất khi view vẽ lại; không chọn được font / nền; không có trạng thái Thinking / Waiting trên model | `SetTemporaryState` / `ClearAllTemporaryStates` ở 2023–2026; chữ `DrawText` có tự mất không; gọi từ luồng timer qua remoting |

Archicad và Tekla: công tắc **Show on model** trên T3Lab Agent Bar tạo / xoá `%APPDATA%\T3LabArchicad\show_on_model.off` và
`%APPDATA%\T3LabTekla\show_on_model.off`; có file thì không hiện gì trên model. Không bao giờ làm bước của AI thất bại.

### 8.5 Chưa build

Máy làm việc này không có dotnet: C# (Revit, AutoCAD, Tekla) **chưa compile**. Python và Ruby đã chạy test (luật nhãn,
Show on model Archicad, smoke bridge); CI build C# ở lần push đầu tiên.
