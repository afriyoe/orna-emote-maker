-- ORNA Dance Showcase — CLIENT
-- Menu pilih emote + posisi, beberapa penari sekaligus, kamera drone,
-- stiker toko & kartu produk (bisa digeser), riak air, pantulan.

local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local RunService = game:GetService("RunService")
local TweenService = game:GetService("TweenService")
local StarterGui = game:GetService("StarterGui")
local UserInputService = game:GetService("UserInputService")
local AvatarEditorService = game:GetService("AvatarEditorService")

local gui = script.Parent
gui.IgnoreGuiInset = true
gui.ResetOnSpawn = false
gui.ZIndexBehavior = Enum.ZIndexBehavior.Sibling

local root = ReplicatedStorage:WaitForChild("OrnaShowcase")
local Config = require(root:WaitForChild("Config"))
local camera = workspace.CurrentCamera

---------------------------------------------------------------------
-- Cadangan search katalog (kalau server tidak bisa)
---------------------------------------------------------------------
root:WaitForChild("ClientCatalogSearch").OnClientInvoke = function(creator, offsale, maxItems)
	local params = CatalogSearchParams.new()
	params.SearchKeyword = ""
	pcall(function() params.CreatorName = creator end)
	pcall(function() params.IncludeOffSale = offsale end)
	pcall(function() params.Limit = 120 end)
	local out = {}
	local pages = AvatarEditorService:SearchCatalog(params)
	while true do
		for _, e in ipairs(pages:GetCurrentPage()) do
			local at = e.AssetType
			if typeof(at) == "EnumItem" then at = at.Name end
			local it = e.ItemType
			if typeof(it) == "EnumItem" then it = it.Name end
			table.insert(out, { Id = e.Id, Name = e.Name, AssetType = at, ItemType = it, Price = e.Price })
		end
		if pages.IsFinished or #out >= maxItems then break end
		pages:AdvanceToNextPageAsync()
	end
	return out
end

---------------------------------------------------------------------
-- Util UI
---------------------------------------------------------------------
pcall(function() StarterGui:SetCoreGuiEnabled(Enum.CoreGuiType.All, false) end)

-- Di HP/tablet: kunci layar ke portrait (9:16) supaya langsung pas untuk TikTok/Reels
local isMobile = UserInputService.TouchEnabled
if isMobile and Config.MOBILE_PORTRAIT ~= false then
	pcall(function() Players.LocalPlayer.PlayerGui.ScreenOrientation = Enum.ScreenOrientation.Portrait end)
end

local function make(class, props, parent)
	local o = Instance.new(class)
	for k, v in pairs(props) do o[k] = v end
	if parent then o.Parent = parent end
	return o
end
local function corner(p, r) return make("UICorner", { CornerRadius = r or UDim.new(0, 12) }, p) end
local function stroke(p, c, t) return make("UIStroke", { Color = c, Thickness = t or 2, ApplyStrokeMode = Enum.ApplyStrokeMode.Border }, p) end
local function pad(p, a) return make("UIPadding", { PaddingLeft = a, PaddingRight = a, PaddingTop = a, PaddingBottom = a }, p) end

local ACCENT = Config.ACCENT or Color3.fromRGB(60, 140, 255)
local DARK = Color3.fromRGB(16, 18, 28)

-- Bingkai aman 9:16 (TikTok/Reels). Semua tampilan video diletakkan di sini.
local safe = make("Frame", {
	AnchorPoint = Vector2.new(0.5, 0.5), Position = UDim2.fromScale(0.5, 0.5),
	Size = UDim2.fromScale(1, 1), BackgroundTransparency = 1, ZIndex = 20,
}, gui)
make("UIAspectRatioConstraint", { AspectRatio = 9 / 16, DominantAxis = Enum.DominantAxis.Height }, safe)
if Config.SHOW_PORTRAIT_GUIDE ~= false then
	local function shade(anchorX)
		return make("Frame", {
			AnchorPoint = Vector2.new(anchorX, 0), Position = UDim2.fromScale(anchorX, 0), Size = UDim2.fromScale(0, 1),
			BackgroundColor3 = Color3.new(0, 0, 0), BackgroundTransparency = 0.45, BorderSizePixel = 0, ZIndex = 19,
		}, gui)
	end
	local L, R = shade(0), shade(1)
	local function upd()
		local sw, fw = gui.AbsoluteSize.X, safe.AbsoluteSize.X
		local side = sw > 0 and math.max(0, (sw - fw) / 2 / sw) or 0
		L.Size = UDim2.fromScale(side, 1); R.Size = UDim2.fromScale(side, 1)
	end
	safe:GetPropertyChangedSignal("AbsoluteSize"):Connect(upd)
	gui:GetPropertyChangedSignal("AbsoluteSize"):Connect(upd)
	task.defer(upd)
end

local statusLabel = make("TextLabel", {
	Size = UDim2.fromScale(1, 0.05), Position = UDim2.fromScale(0, 0.47),
	BackgroundTransparency = 1, TextColor3 = Color3.new(1, 1, 1), TextScaled = true,
	Font = Enum.Font.GothamBold, Text = "Menyiapkan...", ZIndex = 50,
	TextStrokeTransparency = 0.6,
}, safe)
make("UITextSizeConstraint", { MaxTextSize = 26 }, statusLabel)

local flash = make("Frame", {
	Size = UDim2.fromScale(1, 1), BackgroundColor3 = Color3.new(1, 1, 1),
	BackgroundTransparency = 1, BorderSizePixel = 0, ZIndex = 40,
}, gui)

-- Membuat elemen bisa ditarik dengan mouse / jari
local function makeDraggable(frame)
	frame.Active = true
	local dragging, startInput, startPos
	frame.InputBegan:Connect(function(input)
		if input.UserInputType == Enum.UserInputType.MouseButton1 or input.UserInputType == Enum.UserInputType.Touch then
			dragging, startInput, startPos = true, input.Position, frame.Position
			input.Changed:Connect(function()
				if input.UserInputState == Enum.UserInputState.End then dragging = false end
			end)
		end
	end)
	UserInputService.InputChanged:Connect(function(input)
		if dragging and (input.UserInputType == Enum.UserInputType.MouseMovement or input.UserInputType == Enum.UserInputType.Touch) then
			local d = input.Position - startInput
			frame.Position = UDim2.new(startPos.X.Scale, startPos.X.Offset + d.X, startPos.Y.Scale, startPos.Y.Offset + d.Y)
		end
	end)
end

---------------------------------------------------------------------
-- Panggung
---------------------------------------------------------------------
local stagePart = workspace:FindFirstChild(Config.STAGE_PART_NAME, true)
local stageCF
if stagePart and stagePart:IsA("BasePart") then
	stageCF = stagePart.CFrame * CFrame.new(0, stagePart.Size.Y / 2, 0)
else
	local hit = workspace:Raycast(Vector3.new(0, 200, 0), Vector3.new(0, -500, 0))
	stageCF = CFrame.new(0, hit and hit.Position.Y or 0, 0)
end
local stageFlat = CFrame.lookAt(stageCF.Position, stageCF.Position + Vector3.new(stageCF.LookVector.X, 0, stageCF.LookVector.Z))
local skyWorld = workspace:FindFirstChild("OrnaSkyWorld")
local activeLoc = nil
local LOCATIONS = Config.LOCATIONS or { { key = "ocean", name = "Lautan Piano" } }
local waterY = skyWorld and skyWorld:GetAttribute("WaterY")
local surfaceY = waterY or stageFlat.Position.Y

local localFolder = Instance.new("Folder")
localFolder.Name = "OrnaShowcaseLocal"
localFolder.Parent = workspace

-- Posisi grid (dilihat dari kamera):  4 5 6  (belakang)
--                                     1 2 3  (depan)
local SX, SZ = Config.POSITION_SPACING_X or 4, Config.POSITION_SPACING_Z or 4
local FW = Config.POSITION_FORWARD or 3 -- geser semua posisi ke arah kamera
local POS_OFFSET = {
	[1] = Vector3.new(SX, 0, -SZ / 2 - FW),  [2] = Vector3.new(0, 0, -SZ / 2 - FW),  [3] = Vector3.new(-SX, 0, -SZ / 2 - FW),
	[4] = Vector3.new(SX, 0, SZ / 2 - FW),   [5] = Vector3.new(0, 0, SZ / 2 - FW),   [6] = Vector3.new(-SX, 0, SZ / 2 - FW),
}

---------------------------------------------------------------------
-- Kamera drone (langsung aktif)
---------------------------------------------------------------------
local keys = Config.CAMERA_KEYS
local loopLen = keys[#keys].t
local function catmull(p0, p1, p2, p3, t)
	local t2, t3 = t * t, t * t * t
	return 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
end
local function camState(time)
	local tt = time % loopLen
	local i = 1
	while i < #keys - 1 and keys[i + 1].t <= tt do i += 1 end
	local k1, k2 = keys[i], keys[i + 1]
	local k0 = keys[i - 1] or keys[#keys - 1]
	local k3 = keys[i + 2] or keys[2]
	local a = (tt - k1.t) / math.max(k2.t - k1.t, 1e-3)
	a = a * a * (3 - 2 * a)
	local out = {}
	for _, f in ipairs({ "angle", "dist", "height", "fov" }) do out[f] = catmull(k0[f], k1[f], k2[f], k3[f], a) end
	return out
end

local focusPoint = (stageFlat * CFrame.new(0, 3 + Config.LOOK_HEIGHT, 0)).Position
local distScale = 1
local startClock = os.clock()
local dancerPoints = {} -- posisi tiap penari, urut kiri → kanan (diisi setelah menu)
local smoothFocus = focusPoint

-- SUTRADARA KAMERA: urutan shot (lebar / berdua / solo) dengan transisi halus.
-- Saat pindah fokus, kamera mundur dulu lalu masuk lagi.
local CAM = Config.CAMERA or {}
local WIDE_SEC, CLOSE_SEC, TRANS_SEC = CAM.WIDE_SECONDS or 6, CAM.CLOSE_SECONDS or 4, CAM.TRANSITION_SECONDS or 2.2
local CLOSE_DIST = CAM.CLOSE_DIST or 6.8
local shots = { { focus = focusPoint, dist = 11, height = 5.5, fov = 50, dur = 8 } }

local function buildShots()
	shots = {}
	local n = #dancerPoints
	local spread = 0
	for i = 1, n do for j = i + 1, n do
		spread = math.max(spread, (Vector3.new(dancerPoints[i].X, 0, dancerPoints[i].Z) - Vector3.new(dancerPoints[j].X, 0, dancerPoints[j].Z)).Magnitude)
	end end
	local function wide(dur, extra) table.insert(shots, { focus = focusPoint, dist = 10.5 + spread * 0.75 + (extra or 0), height = 5.6 + (extra or 0) * 0.4, fov = 50, dur = dur or WIDE_SEC }) end
	local function solo(i) table.insert(shots, { focus = dancerPoints[i], dist = CLOSE_DIST, height = 3.6, fov = 44, dur = CLOSE_SEC }) end
	local function pair(i, j)
		local m = dancerPoints[i]:Lerp(dancerPoints[j], 0.5)
		local gap = (dancerPoints[i] - dancerPoints[j]).Magnitude
		table.insert(shots, { focus = m, dist = CLOSE_DIST + gap * 0.9, height = 4.2, fov = 46, dur = CLOSE_SEC + 0.5 })
	end
	if n <= 1 then
		-- 1 penari: variasi jarak sambil mengitari
		table.insert(shots, { focus = focusPoint, dist = 10.5, height = 5.2, fov = 48, dur = 5 })
		table.insert(shots, { focus = focusPoint, dist = CLOSE_DIST, height = 3.6, fov = 44, dur = 4 })
		table.insert(shots, { focus = focusPoint, dist = 13, height = 7.5, fov = 52, dur = 5 })
		table.insert(shots, { focus = focusPoint, dist = 8.2, height = 2.8, fov = 45, dur = 4 })
	elseif n == 2 then
		wide(); solo(1); wide(); solo(2); wide(WIDE_SEC + 2, 2)
	else
		local mid = math.ceil(n / 2)
		wide(); pair(1, 2); wide(); solo(mid); wide(WIDE_SEC, 2); pair(n - 1, n); wide(); solo(1); wide(); solo(n)
	end
end

local function smooth(x) return x * x * (3 - 2 * x) end
local totalDur = 0
local function cycleLength() local s = 0 for _, sh in ipairs(shots) do s += sh.dur end return s end
camera.CameraType = Enum.CameraType.Scriptable
RunService:BindToRenderStep("OrnaDroneCam", Enum.RenderPriority.Camera.Value + 1, function(dt)
	local t = math.max(os.clock() - startClock, 0)
	totalDur = cycleLength()
	local tt = t % totalDur
	local idx, acc = 1, 0
	for i, sh in ipairs(shots) do
		if tt < acc + sh.dur then idx = i break end
		acc += sh.dur
	end
	local cur, nxt = shots[idx], shots[idx % #shots + 1]
	local u = tt - acc
	local e = 0
	local trans = math.min(TRANS_SEC, cur.dur * 0.6)
	if u > cur.dur - trans then e = smooth((u - (cur.dur - trans)) / trans) end
	local focus = cur.focus:Lerp(nxt.focus, e)
	local moveBump = ((cur.focus - nxt.focus).Magnitude > 0.5) and (CAM.TRANSITION_ZOOM_OUT or 3.5) or 0
	local dist = cur.dist + (nxt.dist - cur.dist) * e + moveBump * math.sin(math.pi * e)
	local height = cur.height + (nxt.height - cur.height) * e + moveBump * 0.35 * math.sin(math.pi * e)
	local fov = cur.fov + (nxt.fov - cur.fov) * e
	-- orbit drone pelan & terus bergerak
	local angle = 30 * math.sin(t * math.pi * 2 / 24) + 9 * math.sin(t * math.pi * 2 / 9.5)
	local dir = (stageFlat * CFrame.Angles(0, math.rad(angle), 0)).LookVector
	smoothFocus = smoothFocus:Lerp(focus, 1 - math.exp(-(dt or 0.016) * 6))
	local pos = smoothFocus + dir * dist + Vector3.new(0, height - Config.LOOK_HEIGHT, 0)
	local sh = Config.CAMERA_SHAKE
	if sh > 0 then
		pos += Vector3.new(math.noise(t * 0.7, 1) * sh * 4, math.noise(t * 0.6, 2) * sh * 3, math.noise(t * 0.8, 3) * sh * 4)
	end
	local d = (smoothFocus - pos).Magnitude
	local halfH = math.tan(math.rad(fov / 2)) * d
	local aim = smoothFocus + Vector3.new(0, halfH * (Config.FRAME_LOWER or 0.3), 0)
	camera.CFrame = CFrame.lookAt(pos, aim)
	camera.FieldOfView = fov
end)



---------------------------------------------------------------------
-- Tunggu server siap
---------------------------------------------------------------------
local function syncStatus() statusLabel.Text = root:GetAttribute("Status") or "" end
syncStatus()
local statusConn = root:GetAttributeChangedSignal("Status"):Connect(syncStatus)
while not root:GetAttribute("Ready") do root:GetAttributeChangedSignal("Ready"):Wait() end
statusConn:Disconnect()

local emotes = {}
for _, v in ipairs(root.Emotes:GetChildren()) do table.insert(emotes, v) end
table.sort(emotes, function(a, b) return a.Name < b.Name end)
local accountMode = root:GetAttribute("AccountMode") == true
local templates = root.Rigs:GetChildren()
table.sort(templates, function(a, b) return a.Name < b.Name end)
if (#templates == 0 and not accountMode) or #emotes == 0 then
	statusLabel.Text = "Tidak ada rig/emote. Cek Output."
	return
end

local animObjs = {}
for i, ev in ipairs(emotes) do
	local a = Instance.new("Animation")
	a.AnimationId = ev.Value
	animObjs[i] = a
end

---------------------------------------------------------------------
-- MENU
---------------------------------------------------------------------
local selection = {
	rows = {}, brand = Config.DEFAULT_SHOW_BRAND, products = Config.DEFAULT_SHOW_PRODUCTS,
	change = Config.DEFAULT_CHANGE_OUTFITS ~= false,
	switchMode = Config.SWITCH_SECONDS or 2, -- ganti pakaian tiap 1-4 detik
	locIdx = 1, -- lokasi (lihat Config.LOCATIONS)
	brandPct = Config.BRAND_WIDTH_PERCENT or 60,
	productPct = Config.PRODUCT_SIZE_PERCENT or 100,
}
local GENDERS = { { key = "any", label = "Acak (cewek/cowok)" }, { key = "f", label = "Cewek" }, { key = "m", label = "Cowok" } }

-- dropdown melayang (tidak menggeser layout)
local openOverlay
local function closeOverlay() if openOverlay then openOverlay:Destroy(); openOverlay = nil end end
local function dropdown(parent, pos, size, getText, getOptions, onPick)
	local btn = make("TextButton", {
		Position = pos, Size = size, BackgroundColor3 = Color3.fromRGB(44, 50, 72), ZIndex = 103,
		Font = Enum.Font.GothamMedium, TextSize = 14, TextColor3 = Color3.new(1, 1, 1),
		TextXAlignment = Enum.TextXAlignment.Left, TextTruncate = Enum.TextTruncate.AtEnd, Text = getText(),
	}, parent)
	corner(btn, UDim.new(0, 8))
	make("UIPadding", { PaddingLeft = UDim.new(0, 10), PaddingRight = UDim.new(0, 22) }, btn)
	make("TextLabel", { AnchorPoint = Vector2.new(1, 0.5), Position = UDim2.new(1, 16, 0.5, 0), Size = UDim2.fromOffset(14, 14),
		BackgroundTransparency = 1, Text = "▾", TextColor3 = Color3.new(1, 1, 1), TextSize = 14, ZIndex = 104 }, btn)
	local function refresh() btn.Text = getText() end
	btn.MouseButton1Click:Connect(function()
		closeOverlay()
		local opts = getOptions()
		local holder = make("Frame", { Size = UDim2.fromScale(1, 1), BackgroundTransparency = 1, ZIndex = 300 }, gui)
		openOverlay = holder
		local blocker = make("TextButton", { Size = UDim2.fromScale(1, 1), BackgroundTransparency = 1, Text = "", ZIndex = 300 }, holder)
		blocker.MouseButton1Click:Connect(closeOverlay)
		local h = math.min(#opts, 7) * 30 + 8
		local ap, as = btn.AbsolutePosition, btn.AbsoluteSize
		local y = ap.Y + as.Y + 2
		if y + h > gui.AbsoluteSize.Y then y = ap.Y - h - 2 end
		local list = make("ScrollingFrame", {
			Position = UDim2.fromOffset(ap.X, y), Size = UDim2.fromOffset(math.max(as.X, 180), h),
			BackgroundColor3 = Color3.fromRGB(36, 40, 60), ZIndex = 301, ScrollBarThickness = 5,
			AutomaticCanvasSize = Enum.AutomaticSize.Y, CanvasSize = UDim2.new(),
		}, holder)
		corner(list, UDim.new(0, 8)); pad(list, UDim.new(0, 4)); stroke(list, ACCENT, 1)
		make("UIListLayout", { Padding = UDim.new(0, 2) }, list)
		for _, o in ipairs(opts) do
			local ob = make("TextButton", {
				Size = UDim2.new(1, -6, 0, 28), BackgroundColor3 = Color3.fromRGB(50, 56, 82), ZIndex = 302,
				Font = Enum.Font.Gotham, TextSize = 13, TextColor3 = Color3.new(1, 1, 1),
				TextXAlignment = Enum.TextXAlignment.Left, TextTruncate = Enum.TextTruncate.AtEnd, Text = "  " .. o.label,
			}, list)
			corner(ob, UDim.new(0, 6))
			ob.MouseButton1Click:Connect(function() onPick(o.value); refresh(); closeOverlay() end)
		end
	end)
	return refresh
end

local function runMenu()
	statusLabel.Visible = false
	local menu = make("Frame", {
		AnchorPoint = Vector2.new(0.5, 0.5), Position = UDim2.fromScale(0.5, 0.5),
		Size = UDim2.fromScale(0.92, 0.92), BackgroundColor3 = DARK, BackgroundTransparency = 0.05, ZIndex = 100,
	}, gui)
	corner(menu, UDim.new(0, 18)); stroke(menu, ACCENT, 2); pad(menu, UDim.new(0, 14))
	make("UISizeConstraint", { MaxSize = Vector2.new(560, 980) }, menu)
	make("TextLabel", {
		Size = UDim2.new(1, 0, 0, 30), BackgroundTransparency = 1, ZIndex = 101,
		Font = Enum.Font.GothamBlack, TextSize = 22, TextColor3 = Color3.new(1, 1, 1),
		Text = "ORNA EMOTE — Atur Video", TextXAlignment = Enum.TextXAlignment.Left,
	}, menu)

	local list = make("ScrollingFrame", {
		Position = UDim2.new(0, 0, 0, 38), Size = UDim2.new(1, 0, 1, -38 - 58),
		BackgroundTransparency = 1, ZIndex = 101, ScrollBarThickness = 6,
		AutomaticCanvasSize = Enum.AutomaticSize.Y, CanvasSize = UDim2.new(),
	}, menu)
	make("UIListLayout", { Padding = UDim.new(0, 10), SortOrder = Enum.SortOrder.LayoutOrder }, list)
	list:GetPropertyChangedSignal("CanvasPosition"):Connect(closeOverlay)

	local rowCount, addBtn = 0, nil
	local function refreshAdd() addBtn.Visible = #selection.rows < (Config.MAX_DANCERS or 6) end
	local function nextFreePos()
		if #selection.rows == 0 then return 2 end
		local used = {}
		for _, r in ipairs(selection.rows) do used[r.pos] = true end
		for _, p in ipairs({ 1, 2, 3, 4, 5, 6 }) do if not used[p] then return p end end
		return 2
	end
	local function accountLabel(row)
		if row.account == "random" then return "Akun: Acak" end
		if row.account == "manual" then return "Akun: ketik username ↓" end
		if row.account == "blocky" then return "Akun: Default Blocky" end
		if row.account == "headless_m" then return "Akun: Default Headless Cowok" end
		if row.account == "headless_f" then return "Akun: Default Headless Cewek" end
		for k, a in ipairs(Config.ACCOUNT_POOL or {}) do if a.user == row.account then return "Akun: Avatar " .. k end end
		return "Akun: Acak"
	end

	local function addRow()
		rowCount += 1
		local row = { emote = math.min(#selection.rows + 1, #emotes), pos = nextFreePos(), gender = "any", account = "random" }
		table.insert(selection.rows, row)
		local card = make("Frame", { Size = UDim2.new(1, -8, 0, accountMode and 232 or 156), BackgroundColor3 = Color3.fromRGB(28, 32, 48),
			ZIndex = 102, LayoutOrder = rowCount }, list)
		corner(card); pad(card, UDim.new(0, 10))
		local title = make("TextLabel", { Size = UDim2.new(1, -40, 0, 18), BackgroundTransparency = 1, ZIndex = 103,
			Font = Enum.Font.GothamBold, TextSize = 15, TextColor3 = ACCENT, TextXAlignment = Enum.TextXAlignment.Left }, card)
		row.retitle = function()
			for i, r in ipairs(selection.rows) do if r == row then title.Text = "Penari " .. i end end
		end
		row.retitle()
		local del = make("TextButton", { AnchorPoint = Vector2.new(1, 0), Position = UDim2.new(1, 0, 0, 0), Size = UDim2.fromOffset(28, 22),
			BackgroundColor3 = Color3.fromRGB(70, 30, 40), Text = "✕", TextColor3 = Color3.new(1, 1, 1),
			Font = Enum.Font.GothamBold, TextSize = 14, ZIndex = 103 }, card)
		corner(del, UDim.new(0, 6))

		local y = 24
		dropdown(card, UDim2.new(0, 0, 0, y), UDim2.new(1, 0, 0, 32),
			function() return "Emote: " .. (emotes[row.emote]:GetAttribute("DisplayName") or "?") end,
			function()
				local o = {}
				for i, ev in ipairs(emotes) do table.insert(o, { label = ev:GetAttribute("DisplayName") or ("Emote " .. i), value = i }) end
				return o
			end,
			function(v) row.emote = v end)
		y += 38

		if accountMode then
			local refreshAcc
			dropdown(card, UDim2.new(0, 0, 0, y), UDim2.new(0.38, -4, 0, 32),
				function() for _, g in ipairs(GENDERS) do if g.key == row.gender then return g.label end end return "Acak" end,
				function() local o = {} for _, g in ipairs(GENDERS) do table.insert(o, { label = g.label, value = g.key }) end return o end,
				function(v)
					row.gender = v
					if type(row.account) == "number" then
						for _, a in ipairs(Config.ACCOUNT_POOL) do
							if a.user == row.account and v ~= "any" and a.gender ~= v then row.account = "random" end
						end
					end
					if refreshAcc then refreshAcc() end
				end)
			refreshAcc = dropdown(card, UDim2.new(0.38, 4, 0, y), UDim2.new(0.62, -4, 0, 32),
				function() return accountLabel(row) end,
				function()
					local o = { { label = "Acak", value = "random" },
						{ label = "Default Blocky", value = "blocky" },
						{ label = "Default Headless Cowok (jas, rambut hitam)", value = "headless_m" },
						{ label = "Default Headless Cewek (dress, rambut putih)", value = "headless_f" },
						{ label = "✎ Ketik username manual", value = "manual" } }
					for k, a in ipairs(Config.ACCOUNT_POOL) do
						if row.gender == "any" or a.gender == row.gender then
							table.insert(o, { label = ("Avatar %d"):format(k) .. (a.gender == "f" and "  ♀" or "  ♂"), value = a.user })
						end
					end
					return o
				end,
				function(v)
					row.account = v
					if row.userBox then
						row.userBox.Visible = (v == "manual")
						if v == "manual" then row.userBox:CaptureFocus() end
					end
				end)
			y += 38
			row.userBox = make("TextBox", {
				Position = UDim2.new(0, 0, 0, y), Size = UDim2.new(1, 0, 0, 30), Visible = false,
				BackgroundColor3 = Color3.fromRGB(20, 24, 38), ZIndex = 104, ClearTextOnFocus = false,
				Font = Enum.Font.GothamMedium, TextSize = 14, TextColor3 = Color3.new(1, 1, 1),
				PlaceholderText = "Ketik username Roblox (bukan display name)", PlaceholderColor3 = Color3.fromRGB(120, 125, 150),
				Text = "", TextXAlignment = Enum.TextXAlignment.Left,
			}, card)
			corner(row.userBox, UDim.new(0, 8)); stroke(row.userBox, ACCENT, 1)
			make("UIPadding", { PaddingLeft = UDim.new(0, 10) }, row.userBox)
			y += 36
		end

		make("TextLabel", { Position = UDim2.new(0, 0, 0, y), Size = UDim2.new(0, 150, 0, 16), BackgroundTransparency = 1, ZIndex = 103,
			Font = Enum.Font.Gotham, TextSize = 12, TextColor3 = Color3.fromRGB(190, 195, 215),
			Text = "Posisi (atas = belakang)", TextXAlignment = Enum.TextXAlignment.Left }, card)
		local grid = make("Frame", { Position = UDim2.new(0, 0, 0, y + 18), Size = UDim2.fromOffset(140, 56), BackgroundTransparency = 1, ZIndex = 103 }, card)
		local btns, layout = {}, { { 4, 5, 6 }, { 1, 2, 3 } }
		local function paint()
			for p, b in pairs(btns) do b.BackgroundColor3 = (row.pos == p) and ACCENT or Color3.fromRGB(50, 56, 82) end
		end
		for r = 1, 2 do for cc = 1, 3 do
			local p = layout[r][cc]
			local b = make("TextButton", { Position = UDim2.fromOffset((cc - 1) * 46, (r - 1) * 28), Size = UDim2.fromOffset(42, 24),
				Text = tostring(p), Font = Enum.Font.GothamBold, TextSize = 14, TextColor3 = Color3.new(1, 1, 1), ZIndex = 104 }, grid)
			corner(b, UDim.new(0, 6)); btns[p] = b
			b.MouseButton1Click:Connect(function() row.pos = p; paint() end)
		end end
		paint()
		make("TextLabel", { Position = UDim2.new(0, 152, 0, y + 20), Size = UDim2.new(1, -152, 0, 40), BackgroundTransparency = 1, ZIndex = 103,
			Font = Enum.Font.Gotham, TextSize = 11, TextColor3 = Color3.fromRGB(150, 155, 180), TextWrapped = true,
			TextXAlignment = Enum.TextXAlignment.Left, TextYAlignment = Enum.TextYAlignment.Top,
			Text = "1 2 3 = depan (dekat kamera)\n4 5 6 = belakang" }, card)

		del.MouseButton1Click:Connect(function()
			if #selection.rows <= 1 then return end
			for i, r in ipairs(selection.rows) do if r == row then table.remove(selection.rows, i) break end end
			closeOverlay(); card:Destroy()
			for _, r in ipairs(selection.rows) do r.retitle() end
			refreshAdd()
		end)
		refreshAdd()
	end

	addBtn = make("TextButton", { Size = UDim2.new(1, -8, 0, 38), BackgroundColor3 = Color3.fromRGB(36, 44, 70), ZIndex = 102, LayoutOrder = 9999,
		Font = Enum.Font.GothamBold, TextSize = 16, TextColor3 = ACCENT, Text = "+  Tambah Emote / Penari" }, list)
	corner(addBtn); stroke(addBtn, ACCENT, 1.5)
	addBtn.MouseButton1Click:Connect(addRow)
	addRow()

	local function checkbox(order, label, key)
		local b = make("TextButton", { Size = UDim2.new(1, -8, 0, 32), LayoutOrder = order,
			BackgroundColor3 = Color3.fromRGB(28, 32, 48), ZIndex = 102, Text = "", AutoButtonColor = true }, list)
		corner(b, UDim.new(0, 8))
		local box = make("TextLabel", { Position = UDim2.fromOffset(8, 4), Size = UDim2.fromOffset(24, 24), BackgroundColor3 = Color3.fromRGB(50, 56, 82),
			Font = Enum.Font.GothamBlack, TextSize = 18, TextColor3 = Color3.new(1, 1, 1), ZIndex = 103 }, b)
		corner(box, UDim.new(0, 6))
		make("TextLabel", { Position = UDim2.fromOffset(42, 0), Size = UDim2.new(1, -50, 1, 0), BackgroundTransparency = 1, ZIndex = 103,
			Font = Enum.Font.GothamMedium, TextSize = 14, TextColor3 = Color3.new(1, 1, 1), TextXAlignment = Enum.TextXAlignment.Left, Text = label }, b)
		local function paintBox()
			box.Text = selection[key] and "✓" or ""
			box.BackgroundColor3 = selection[key] and ACCENT or Color3.fromRGB(50, 56, 82)
		end
		paintBox()
		b.MouseButton1Click:Connect(function() selection[key] = not selection[key]; paintBox() end)
	end
	local function stepper(order, label, key, step, minV, maxV, fmt)
		local f = make("Frame", { Size = UDim2.new(1, -8, 0, 32), LayoutOrder = order,
			BackgroundColor3 = Color3.fromRGB(28, 32, 48), ZIndex = 102 }, list)
		corner(f, UDim.new(0, 8))
		make("TextLabel", { Position = UDim2.fromOffset(12, 0), Size = UDim2.new(1, -150, 1, 0), BackgroundTransparency = 1, ZIndex = 103,
			Font = Enum.Font.GothamMedium, TextSize = 14, TextColor3 = Color3.new(1, 1, 1), TextXAlignment = Enum.TextXAlignment.Left, Text = label }, f)
		local val = make("TextLabel", { AnchorPoint = Vector2.new(1, 0.5), Position = UDim2.new(1, -38, 0.5, 0), Size = UDim2.fromOffset(66, 24), TextScaled = true,
			BackgroundTransparency = 1, ZIndex = 103, Font = Enum.Font.GothamBold, TextSize = 15, TextColor3 = ACCENT }, f)
		local function show() val.Text = fmt and fmt(selection[key]) or (selection[key] .. "%") end
		local function btn(x, t, d)
			local b = make("TextButton", { AnchorPoint = Vector2.new(1, 0.5), Position = UDim2.new(1, x, 0.5, 0), Size = UDim2.fromOffset(30, 24),
				BackgroundColor3 = Color3.fromRGB(50, 56, 82), Text = t, Font = Enum.Font.GothamBlack, TextSize = 16,
				TextColor3 = Color3.new(1, 1, 1), ZIndex = 103 }, f)
			corner(b, UDim.new(0, 6))
			b.MouseButton1Click:Connect(function() selection[key] = math.clamp(selection[key] + d, minV, maxV); show() end)
		end
		btn(-104, "−", -step); btn(-6, "+", step)
		show()
	end
	make("TextLabel", { Size = UDim2.new(1, -8, 0, 22), LayoutOrder = 10000, BackgroundTransparency = 1, ZIndex = 102,
		Font = Enum.Font.GothamBold, TextSize = 15, TextColor3 = ACCENT, TextXAlignment = Enum.TextXAlignment.Left, Text = "Pengaturan video" }, list)
	stepper(10001, "Lokasi", "locIdx", 1, 1, #LOCATIONS, function(v) return LOCATIONS[v].name end)
	checkbox(10002, "Ganti pakaian", "change")
	stepper(10003, "Ganti pakaian tiap", "switchMode", 1, 1, 4, function(v) return v .. " dtk" end)
	checkbox(10004, "Tampilkan logo + nama toko", "brand")
	stepper(10005, "Lebar logo + nama toko (100% = penuh)", "brandPct", 5, 20, 100)
	checkbox(10006, "Tampilkan produk (foto + nama emote)", "products")
	stepper(10007, "Ukuran produk", "productPct", 10, 30, 300)

	local go = make("TextButton", { AnchorPoint = Vector2.new(0, 1), Position = UDim2.new(0, 0, 1, 0), Size = UDim2.new(1, 0, 0, 48),
		BackgroundColor3 = ACCENT, ZIndex = 102, Font = Enum.Font.GothamBlack, TextSize = 20, TextColor3 = Color3.new(1, 1, 1), Text = "▶  MULAI" }, menu)
	corner(go, UDim.new(0, 10))
	local started = Instance.new("BindableEvent")
	go.MouseButton1Click:Connect(function() started:Fire() end)
	started.Event:Wait()
	closeOverlay()
	menu:Destroy()
end

-- MODE OTOMATIS dari dashboard: lewati menu, tampil portrait
do -- tunggu server selesai membaca launchData (maks 10 detik)
	local t0 = os.clock()
	while not root:GetAttribute("JobChecked") and os.clock() - t0 < 10 do task.wait(0.1) end
end
local jobJson = root:GetAttribute("JobJson")
if jobJson then
	local ok, job = pcall(function() return game:GetService("HttpService"):JSONDecode(jobJson) end)
	if ok and type(job) == "table" then
		pcall(function() Players.LocalPlayer.PlayerGui.ScreenOrientation = Enum.ScreenOrientation.Portrait end)
		selection.change = job.change ~= false
		for li, l in ipairs(LOCATIONS) do if l.key == job.location then selection.locIdx = li end end
		local sm = tonumber(job.switchMode)
		if sm and sm >= 1 then selection.switchMode = math.clamp(sm, 1, 4) end
		selection.brand = job.brand ~= false
		selection.products = job.products ~= false
		selection.brandPct = tonumber(job.brandPct) or selection.brandPct
		selection.productPct = tonumber(job.productPct) or selection.productPct
		selection.rows = {}
		for _, d in ipairs(job.dancers or {}) do
			local emoteIdx = 1
			if type(d.emote) == "table" then
				for i, ev in ipairs(emotes) do
					if d.emote.type == "catalog" and ev:GetAttribute("AssetId") == tonumber(d.emote.id) then emoteIdx = i end
					if d.emote.type == "default" and ev:GetAttribute("AssetId") == 0
						and Config.DEFAULT_DANCES[tonumber(d.emote.index) or 1]
						and ev:GetAttribute("DisplayName") == Config.DEFAULT_DANCES[tonumber(d.emote.index) or 1].Name then emoteIdx = i end
				end
			end
			local acc = d.account
			if type(acc) == "table" and acc.avatar then
				local entry = Config.ACCOUNT_POOL[tonumber(acc.avatar)]
				acc = entry and entry.user or "random"
			end
			table.insert(selection.rows, { emote = emoteIdx, pos = tonumber(d.pos) or 2, gender = d.gender or "any", account = acc })
		end
		if #selection.rows == 0 then selection.rows = { { emote = 1, pos = 2, gender = "any", account = "random" } } end
	end
end

if jobJson and #selection.rows > 0 then
	-- sudah diisi dari job
elseif Config.SHOW_MENU ~= false then
	runMenu()
else
	selection.rows = { { emote = 1, pos = 2, gender = "any", account = "random" } }
end

-- posisi dobel → geser ke posisi kosong
do
	local used = {}
	for _, r in ipairs(selection.rows) do
		if used[r.pos] then
			for _, p in ipairs({ 1, 2, 3, 4, 5, 6 }) do if not used[p] then r.pos = p break end end
		end
		used[r.pos] = true
	end
end

---------------------------------------------------------------------
-- STIKER TOKO & KARTU PRODUK (di dalam bingkai 9:16, bisa digeser)
---------------------------------------------------------------------
local overlayTop = 0.11 -- di bawah area UI atas TikTok
if jobJson or isMobile then
	for _, ch in ipairs(gui:GetChildren()) do
		if ch:IsA("Frame") and ch.ZIndex == 19 then ch.Visible = false end -- bayangan bingkai tidak perlu di HP portrait
	end
end

if selection.brand then
	-- lebar = persen dari bingkai portrait (100% = ujung kiri ke ujung kanan)
	local pct = math.clamp((selection.brandPct or 60) / 100, 0.2, 1)
	local ASPECT = 4.6
	local brand = make("Frame", {
		AnchorPoint = Vector2.new(0.5, 0), Position = UDim2.fromScale(0.5, overlayTop),
		Size = UDim2.fromScale(pct, 1), BackgroundColor3 = Color3.new(1, 1, 1), ZIndex = 30,
	}, safe)
	make("UIAspectRatioConstraint", { AspectRatio = ASPECT, DominantAxis = Enum.DominantAxis.Width }, brand)
	corner(brand, UDim.new(0.22, 0))
	local logoId = Config.LOGO_IMAGE_ID or 0
	local logo = make("ImageLabel", {
		AnchorPoint = Vector2.new(0, 0.5), Position = UDim2.new(0.025, 0, 0.5, 0),
		Size = UDim2.fromScale(0.8, 0.8), SizeConstraint = Enum.SizeConstraint.RelativeYY,
		BackgroundColor3 = DARK, ZIndex = 31, ScaleType = Enum.ScaleType.Crop,
		Image = logoId > 0 and ("rbxassetid://" .. logoId) or "",
	}, brand)
	corner(logo, UDim.new(0.18, 0))
	if logoId <= 0 then
		make("TextLabel", { Size = UDim2.fromScale(1, 1), BackgroundTransparency = 1, ZIndex = 32, Font = Enum.Font.GothamBlack,
			TextScaled = true, TextColor3 = Color3.new(1, 1, 1), Text = "ORNA" }, logo)
	end
	-- area teks: dari kanan logo sampai ujung kanan kotak
	local textX = 0.025 + 0.8 / ASPECT + 0.035
	make("TextLabel", {
		Position = UDim2.fromScale(textX, 0.14), Size = UDim2.fromScale(0.96 - textX, 0.44), BackgroundTransparency = 1, ZIndex = 32,
		Font = Enum.Font.GothamBlack, TextScaled = true, TextColor3 = Color3.fromRGB(20, 22, 30),
		TextXAlignment = Enum.TextXAlignment.Left, Text = Config.BRAND_TITLE or "ORNA EMOTE",
	}, brand)
	make("TextLabel", {
		Position = UDim2.fromScale(textX, 0.6), Size = UDim2.fromScale(0.96 - textX, 0.26), BackgroundTransparency = 1, ZIndex = 32,
		Font = Enum.Font.GothamMedium, TextScaled = true, TextColor3 = Color3.fromRGB(110, 115, 130),
		TextXAlignment = Enum.TextXAlignment.Left, Text = Config.BRAND_CAPTION or "",
	}, brand)
	makeDraggable(brand)
	overlayTop += (pct * 9 / 16) / ASPECT + 0.015
end

if selection.products then
	local chosen, seen = {}, {}
	for _, r in ipairs(selection.rows) do
		if not seen[r.emote] then seen[r.emote] = true; table.insert(chosen, emotes[r.emote]) end
	end
	local n = #chosen
	local gap = 0.025
	local scale = math.clamp((selection.productPct or 100) / 100, 0.3, 3)
	local w = math.min(0.2 * scale, (0.96 - gap * (n - 1)) / n)
	local totalW = n * w + (n - 1) * gap
	for i, ev in ipairs(chosen) do
		local x = 0.5 - totalW / 2 + (i - 1) * (w + gap)
		local cardF = make("Frame", {
			Position = UDim2.fromScale(x, overlayTop), Size = UDim2.fromScale(w, 1),
			BackgroundColor3 = Color3.fromRGB(26, 28, 36), BackgroundTransparency = 0.05, ZIndex = 30,
		}, safe)
		make("UIAspectRatioConstraint", { AspectRatio = 0.72, DominantAxis = Enum.DominantAxis.Width }, cardF)
		corner(cardF, UDim.new(0.08, 0))
		local id = ev:GetAttribute("AssetId") or 0
		local img = make("ImageLabel", {
			Position = UDim2.fromScale(0.07, 0.05), Size = UDim2.fromScale(0.86, 0.6),
			BackgroundColor3 = Color3.fromRGB(48, 50, 60), ZIndex = 31, ScaleType = Enum.ScaleType.Fit,
			Image = id > 0 and ("rbxthumb://type=Asset&id=%d&w=420&h=420"):format(id)
				or ((Config.LOGO_IMAGE_ID or 0) > 0 and ("rbxassetid://" .. Config.LOGO_IMAGE_ID) or ""),
		}, cardF)
		corner(img, UDim.new(0.1, 0))
		local nameL = make("TextLabel", {
			Position = UDim2.fromScale(0.07, 0.68), Size = UDim2.fromScale(0.86, 0.2), BackgroundTransparency = 1, ZIndex = 31,
			Font = Enum.Font.GothamBold, TextColor3 = Color3.new(1, 1, 1), TextWrapped = true,
			TextTruncate = Enum.TextTruncate.AtEnd, TextXAlignment = Enum.TextXAlignment.Left,
			TextYAlignment = Enum.TextYAlignment.Top, Text = ev:GetAttribute("DisplayName") or "Emote",
		}, cardF)
		local price = ev:GetAttribute("Price") or -1
		local sub = make("TextLabel", {
			Position = UDim2.fromScale(0.07, 0.88), Size = UDim2.fromScale(0.86, 0.08), BackgroundTransparency = 1, ZIndex = 31,
			Font = Enum.Font.GothamMedium, TextColor3 = Color3.fromRGB(180, 185, 200), TextXAlignment = Enum.TextXAlignment.Left,
			TextScaled = true, Text = price >= 0 and ("R$ " .. price) or (Config.BRAND_TITLE or ""),
		}, cardF)
		local function fit()
			local h = nameL.AbsoluteSize.Y
			if h > 0 then nameL.TextSize = math.max(7, math.floor(h / 2.35)) end -- muat 2 baris
		end
		nameL:GetPropertyChangedSignal("AbsoluteSize"):Connect(fit)
		task.defer(fit)
		makeDraggable(cardF)
	end
end

---------------------------------------------------------------------
-- Penari
---------------------------------------------------------------------
local HIDE = Vector3.new(0, -2000, 0)
local danceClock = os.clock()

local slots = {}
for i, r in ipairs(selection.rows) do
	slots[i] = { emote = r.emote, pos = r.pos, model = nil, refl = nil, templates = templates }
end

-- MODE AKUN: minta server merakit avatar untuk tiap penari (akun berbeda)
if accountMode then
	statusLabel.Visible = true
	statusLabel.Text = "Memuat avatar..."
	local conn = root:GetAttributeChangedSignal("Status"):Connect(function() statusLabel.Text = root:GetAttribute("Status") or "" end)
	local specs = {}
	for _, r in ipairs(selection.rows) do
		local acc = r.account
		if acc == "manual" then
			local name = r.userBox and r.userBox.Text:gsub("^%s+", ""):gsub("%s+$", ""):gsub("^@", "") or ""
			acc = (name ~= "") and { username = name } or "random"
		end
		table.insert(specs, { gender = r.gender, account = acc })
	end
	local locKey = (LOCATIONS[selection.locIdx] or LOCATIONS[1]).key
	local ok, res = pcall(function() return root.BuildDancers:InvokeServer(specs, selection.change, locKey) end)
	conn:Disconnect()
	if not ok then statusLabel.Text = "Gagal memuat avatar: " .. tostring(res) return end
	-- lokasi selain laut: pakai permukaan lantai lokasi itu (pantulan + percikan), tanpa kelopak sakura
	if locKey ~= "ocean" then
		activeLoc = workspace:WaitForChild("OrnaLocationActive", 10)
		if activeLoc then
			if activeLoc:GetAttribute("NoReflection") then
				waterY = nil   -- lantai padat: tanpa pantulan penari
			else
				waterY = activeLoc:GetAttribute("WaterY") or waterY
			end
			surfaceY = activeLoc:GetAttribute("FloorY") or waterY or surfaceY
			skyWorld = nil
		end
	end
	for i, s in ipairs(slots) do
		local f = root.Dancers:WaitForChild("D" .. i, 10)
		local list = f and f:GetChildren() or {}
		table.sort(list, function(a, b) return a.Name < b.Name end)
		s.templates = list
	end
end

-- fokus kamera = tengah semua posisi; zoom keluar kalau banyak penari
do
	local sum, maxR = Vector3.zero, 0
	for _, s in ipairs(slots) do
		sum += POS_OFFSET[s.pos]
		maxR = math.max(maxR, POS_OFFSET[s.pos].Magnitude)
	end
	local c = sum / #slots
	focusPoint = (stageFlat * CFrame.new(c.X, 3 + Config.LOOK_HEIGHT, c.Z)).Position
	smoothFocus = focusPoint
	-- urut kiri → kanan dilihat dari kamera (X lokal besar = kiri)
	local ordered = {}
	for _, s in ipairs(slots) do table.insert(ordered, POS_OFFSET[s.pos]) end
	table.sort(ordered, function(a, b) return a.X > b.X end)
	dancerPoints = {}
	for _, o in ipairs(ordered) do
		table.insert(dancerPoints, (stageFlat * CFrame.new(o.X, 3 + Config.LOOK_HEIGHT, o.Z)).Position)
	end
	buildShots()
	distScale = 1 + maxR * 0.12 + (#slots > 1 and 0.15 or 0)
end

local function placeRig(tpl, slot, mirrored)
	local rig = tpl:Clone()
	local hum = rig:FindFirstChildOfClass("Humanoid")
	local hrp = rig:FindFirstChild("HumanoidRootPart")
	if not (hum and hrp) then rig:Destroy() return nil end
	hrp.Anchored = true
	pcall(function() hum.EvaluateStateMachine = false end)
	for _, d in ipairs(rig:GetDescendants()) do
		if d:IsA("BasePart") then d.CanCollide = false; d.CanQuery = false; if mirrored then d.CastShadow = false end end
	end
	local floorOffset = hum.HipHeight + hrp.Size.Y / 2
	local off = POS_OFFSET[slot.pos]
	-- arahkan berdasarkan HumanoidRootPart (depan karakter) supaya pasti menghadap kamera
	local rel = rig:GetPivot():ToObjectSpace(hrp.CFrame)
	local pos = (stageFlat * CFrame.new(off.X, floorOffset, off.Z)).Position
	local hrpCF = CFrame.lookAt(pos, pos + stageFlat.LookVector)
	if Config.FACE_FLIP then hrpCF *= CFrame.Angles(0, math.pi, 0) end
	if mirrored then
		if not waterY then rig:Destroy() return nil end
		local p = hrpCF.Position
		hrpCF = CFrame.new(p.X, 2 * waterY - p.Y, p.Z) * hrpCF.Rotation * CFrame.Angles(0, 0, math.pi)
	end
	local cf = hrpCF * rel:Inverse()
	rig:PivotTo(cf + HIDE)
	rig.Parent = localFolder
	local animator = hum:FindFirstChildOfClass("Animator") or Instance.new("Animator", hum)
	local ok, tr = pcall(animator.LoadAnimation, animator, animObjs[slot.emote])
	if ok and tr then
		tr.Looped = true
		tr.Priority = Enum.AnimationPriority.Action4
		tr:Play(0)
		local len = tr.Length > 0 and tr.Length or 1
		tr.TimePosition = (os.clock() - danceClock) % len
	end
	rig:PivotTo(cf)
	return rig
end

---------------------------------------------------------------------
-- Efek kilau + riak
---------------------------------------------------------------------
local function newEmitterPart(size)
	local p = make("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false,
		Transparency = 1, Size = size }, localFolder)
	return p
end
local sparklePart = newEmitterPart(Vector3.new(3, 5, 3))
local emitter = make("ParticleEmitter", {
	Enabled = false, Shape = Enum.ParticleEmitterShape.Box, Rate = 0,
	Lifetime = NumberRange.new(0.4, 0.8), Speed = NumberRange.new(2, 6), SpreadAngle = Vector2.new(180, 180),
	LightEmission = 1, Texture = "rbxasset://textures/particles/sparkles_main.dds",
	Size = NumberSequence.new({ NumberSequenceKeypoint.new(0, 0.5), NumberSequenceKeypoint.new(1, 0) }),
	Color = ColorSequence.new({
		ColorSequenceKeypoint.new(0.00, Color3.fromRGB(255, 80, 80)),
		ColorSequenceKeypoint.new(0.25, Color3.fromRGB(255, 220, 80)),
		ColorSequenceKeypoint.new(0.50, Color3.fromRGB(80, 255, 160)),
		ColorSequenceKeypoint.new(0.75, Color3.fromRGB(80, 170, 255)),
		ColorSequenceKeypoint.new(1.00, Color3.fromRGB(220, 100, 255)),
	}),
}, sparklePart)

local splashPart = newEmitterPart(Vector3.new(0.4, 0.1, 0.4))
local splash = make("ParticleEmitter", {
	Enabled = false, Rate = 0, Texture = "rbxasset://textures/particles/sparkles_main.dds",
	Color = ColorSequence.new(Color3.fromRGB(235, 245, 255)), LightEmission = 0.6,
	Size = NumberSequence.new({ NumberSequenceKeypoint.new(0, 0.18), NumberSequenceKeypoint.new(1, 0.04) }),
	Transparency = NumberSequence.new({ NumberSequenceKeypoint.new(0, 0.1), NumberSequenceKeypoint.new(1, 1) }),
	Lifetime = NumberRange.new(0.35, 0.6), Speed = NumberRange.new(3, 7), SpreadAngle = Vector2.new(35, 35),
	Acceleration = Vector3.new(0, -45, 0), EmissionDirection = Enum.NormalId.Top,
}, splashPart)

local function ringAt(pos, delayT, maxD, startThick, life)
	task.delay(delayT, function()
		local p = make("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
			Size = Vector3.new(0.4, 0.05, 0.4), CFrame = CFrame.new(pos.X, surfaceY + 0.05, pos.Z) }, localFolder)
		local sg = make("SurfaceGui", { Face = Enum.NormalId.Top, SizingMode = Enum.SurfaceGuiSizingMode.FixedSize,
			CanvasSize = Vector2.new(256, 256), LightInfluence = 0.4, Brightness = 1.6 }, p)
		local f = make("Frame", { Size = UDim2.fromScale(1, 1), BackgroundTransparency = 1 }, sg)
		corner(f, UDim.new(0.5, 0))
		local st = make("UIStroke", { Color = Config.RIPPLE_COLOR, Thickness = startThick, Transparency = 0.15 }, f)
		local ti = TweenInfo.new(life, Enum.EasingStyle.Quad, Enum.EasingDirection.Out)
		TweenService:Create(p, ti, { Size = Vector3.new(maxD, 0.05, maxD) }):Play()
		TweenService:Create(st, ti, { Transparency = 1, Thickness = 1.5 }):Play()
		task.delay(life + 0.05, function() p:Destroy() end)
	end)
end

local function ripple(pos, strength)
	if not Config.RIPPLES then return end
	if activeLoc and activeLoc:GetAttribute("NoRipples") then return end -- lokasi tanpa genangan di bawah kaki
	strength = math.clamp(strength or 1, 0.4, 1.3)
	for k = 0, Config.RIPPLE_RINGS - 1 do
		ringAt(pos, k * 0.11, Config.RIPPLE_SIZE * strength * (1 - k * 0.22), 22 - k * 5, 1.25 - k * 0.15)
	end
	if Config.SPLASH then
		splashPart.CFrame = CFrame.new(pos.X, surfaceY + 0.05, pos.Z)
		splash:Emit(math.floor(10 * strength))
	end
end


---------------------------------------------------------------------
-- Kelopak sakura gugur + kelopak mengapung (hilang sendiri)
---------------------------------------------------------------------
do
	local pmin = skyWorld and skyWorld:GetAttribute("PetalMin")
	local pmax = skyWorld and skyWorld:GetAttribute("PetalMax")
	if pmin and pmax then
		local center = (pmin + pmax) / 2
		local size = pmax - pmin
		local PETAL_COLORS = { Color3.fromRGB(255, 182, 208), Color3.fromRGB(250, 160, 192), Color3.fromRGB(255, 214, 228) }
		local wind = Vector3.new(-0.6, 0, -0.35) -- hembusan pelan ke arah panggung
		local src = make("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
			Size = Vector3.new(size.X * 0.8, 1, size.Z * 0.8), CFrame = CFrame.new(center.X, pmin.Y + size.Y * 0.35, center.Z) }, localFolder)
		make("ParticleEmitter", {
			Rate = 7, Lifetime = NumberRange.new(7, 10), Speed = NumberRange.new(0.3, 0.8),
			EmissionDirection = Enum.NormalId.Bottom, SpreadAngle = Vector2.new(40, 40),
			Acceleration = Vector3.new(wind.X, -1.1, wind.Z), Drag = 0.4,
			Rotation = NumberRange.new(0, 360), RotSpeed = NumberRange.new(-120, 120),
			Size = NumberSequence.new(0.16), LightInfluence = 1, LightEmission = 0.05,
			Color = ColorSequence.new(PETAL_COLORS[1], PETAL_COLORS[3]),
			Transparency = NumberSequence.new({ NumberSequenceKeypoint.new(0, 1), NumberSequenceKeypoint.new(0.05, 0.05),
				NumberSequenceKeypoint.new(0.92, 0.05), NumberSequenceKeypoint.new(1, 1) }),
			Orientation = Enum.ParticleOrientation.VelocityPerpendicular,
			Shape = Enum.ParticleEmitterShape.Box,
		}, src)

		-- kelopak di permukaan air: muncul, hanyut pelan, lalu memudar & hilang
		local alive, MAX = 0, 45
		local rng = Random.new()
		task.spawn(function()
			while true do
				task.wait(rng:NextNumber(0.25, 0.6))
				if alive < MAX then
					alive += 1
					local r = math.max(size.X, size.Z) * 0.65
					local a = rng:NextNumber(0, math.pi * 2)
					local d = math.sqrt(rng:NextNumber()) * r
					local pos = Vector3.new(center.X + math.cos(a) * d, surfaceY + 0.03, center.Z + math.sin(a) * d) + wind * rng:NextNumber(2, 8)
					local petal = make("Part", {
						Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false,
						Size = Vector3.new(0.22, 0.02, 0.16), Material = Enum.Material.SmoothPlastic,
						Color = PETAL_COLORS[rng:NextInteger(1, 3)], Transparency = 0.05,
						CFrame = CFrame.new(pos) * CFrame.Angles(0, rng:NextNumber(0, math.pi * 2), 0),
					}, localFolder)
					ringAt(pos, 0, 1.4, 9, 0.9)
					local life = rng:NextNumber(4, 7)
					TweenService:Create(petal, TweenInfo.new(life, Enum.EasingStyle.Linear), {
						CFrame = petal.CFrame + wind * life * 0.6 + Vector3.new(0, 0, 0),
					}):Play()
					task.delay(life * 0.7, function()
						TweenService:Create(petal, TweenInfo.new(life * 0.3), { Transparency = 1 }):Play()
					end)
					task.delay(life, function() petal:Destroy(); alive -= 1 end)
				end
			end
		end)
	end
end

local footState = {}
RunService.Heartbeat:Connect(function(dt)
	local now = os.clock()
	for si, slot in ipairs(slots) do
		local model = slot.model
		if model and model.Parent then
			for _, fname in ipairs({ "LeftFoot", "RightFoot" }) do
				local foot = model:FindFirstChild(fname)
				if foot then
					local key = si .. fname
					local bottom = foot.Position.Y - foot.Size.Y / 2
					local st = footState[key]
					if not st or st.model ~= model then
						st = { model = model, y = bottom, last = now }
						footState[key] = st
					end
					local th = surfaceY + Config.FOOT_TOUCH_HEIGHT
					local near, wasAbove = bottom <= th, st.y > th
					local xz = Vector3.new(foot.Position.X, 0, foot.Position.Z)
					local vy = (bottom - st.y) / math.max(dt, 1e-3)
					local slid = st.lastXZ and near and (xz - st.lastXZ).Magnitude > 0.9
					if near and (wasAbove or slid) and now - st.last > 0.16 then
						ripple(Vector3.new(foot.Position.X, surfaceY, foot.Position.Z), wasAbove and math.clamp(-vy / 12, 0.5, 1.3) or 0.6)
						st.last, st.lastXZ = now, xz
					elseif not near then st.lastXZ = nil
					elseif not st.lastXZ then st.lastXZ = xz end
					st.y = bottom
				end
			end
		end
	end
end)

---------------------------------------------------------------------
-- Hujan (lokasi yang mengaktifkan atribut Rain): butiran jatuh di sekitar kamera + riak di genangan
---------------------------------------------------------------------
if activeLoc and activeLoc:GetAttribute("Rain") then
	local cam = workspace.CurrentCamera
	local rainPart = make("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
		Size = Vector3.new(70, 1, 70) }, localFolder)
	for _ = 1, 2 do
		make("ParticleEmitter", {
			Rate = 480, Lifetime = NumberRange.new(0.55, 0.75), Speed = NumberRange.new(62, 72),
			EmissionDirection = Enum.NormalId.Bottom, SpreadAngle = Vector2.new(4, 4),
			Size = NumberSequence.new(0.07), Squash = NumberSequence.new(3.5),
			Orientation = Enum.ParticleOrientation.VelocityParallel,
			Color = ColorSequence.new(Color3.fromRGB(200, 210, 240)), LightEmission = 0.35, LightInfluence = 0.7,
			Transparency = NumberSequence.new({ NumberSequenceKeypoint.new(0, 0.55), NumberSequenceKeypoint.new(1, 0.7) }),
			Shape = Enum.ParticleEmitterShape.Box,
		}, rainPart)
	end
	RunService.RenderStepped:Connect(function()
		local p = cam.CFrame.Position + cam.CFrame.LookVector * 22
		rainPart.CFrame = CFrame.new(p.X, math.max(p.Y, surfaceY) + 32, p.Z)
	end)
	-- tetes hujan di genangan sekitar penari
	task.spawn(function()
		local rng = Random.new()
		while activeLoc.Parent do
			task.wait(rng:NextNumber(0.05, 0.14))
			local c = stageFlat.Position
			local pos = Vector3.new(c.X + rng:NextNumber(-16, 16), surfaceY, c.Z + rng:NextNumber(-12, 14))
			ringAt(pos, 0, rng:NextNumber(0.6, 1.2), 7, 0.5)
		end
	end)
end

---------------------------------------------------------------------
-- Mulai
---------------------------------------------------------------------
statusLabel.Visible = true
for i = Config.START_DELAY, 1, -1 do
	statusLabel.Text = ("Mulai dalam %d..."):format(i)
	task.wait(1)
end
statusLabel.Visible = false
startClock = os.clock()
danceClock = os.clock()

local outfitIdx = 0

local function templateFor(s, si, idx)
	local list = s.templates
	return accountMode and list[(idx - 1) % #list + 1] or list[(idx + si - 2) % #list + 1]
end

-- Kumpulan avatar per penari dibuat SEKALI sebelum mulai (saat layar "Menyiapkan"), lalu saat ganti pakaian
-- cukup dipindah/tukar: tidak ada pembuatan avatar di tengah rekaman -> tidak tersendat.
local POOL_MAX = Config.OUTFIT_POOL_MAX or 6

local function setRigActive(rig, on, cf)
	if not rig or not cf then return end
	local hum = rig:FindFirstChildOfClass("Humanoid")
	local animator = hum and hum:FindFirstChildOfClass("Animator")
	if on then
		rig:PivotTo(cf)
		if animator then
			for _, tr in ipairs(animator:GetPlayingAnimationTracks()) do
				local len = tr.Length > 0 and tr.Length or 1
				tr.TimePosition = (os.clock() - danceClock) % len
				tr:AdjustSpeed(1)
			end
		end
	else
		if animator then
			for _, tr in ipairs(animator:GetPlayingAnimationTracks()) do tr:AdjustSpeed(0) end
		end
		rig:PivotTo(cf + HIDE)
	end
end

local function buildPools()
	for si, s in ipairs(slots) do
		s.pool = {}
		local n = math.min(#s.templates, POOL_MAX)
		if n > 1 then
			for k = 1, n do
				local tpl = templateFor(s, si, k)
				local m = placeRig(tpl, s, false)
				local r = placeRig(tpl, s, true)
				local entry = { model = m, refl = r, cf = m and m:GetPivot(), rcf = r and r:GetPivot() }
				setRigActive(m, false, entry.cf); setRigActive(r, false, entry.rcf)
				table.insert(s.pool, entry)
				RunService.Heartbeat:Wait()
			end
		end
	end
end

local function switchAll(withFx)
	outfitIdx += 1
	-- penari yang benar-benar ganti outfit (punya >1 outfit); yang cuma 1 outfit tidak diberi efek
	local changing = {}
	for si, s in ipairs(slots) do
		if s.model == nil or #s.templates > 1 then changing[si] = true end
	end
	if withFx and next(changing) then
		if Config.SPARKLES_ON_SWITCH then
			for si, s in ipairs(slots) do
				if changing[si] then
					local off = POS_OFFSET[s.pos]
					sparklePart.CFrame = stageFlat * CFrame.new(off.X, 3, off.Z)
					emitter:Emit(math.floor(40 / #slots) + 8)
				end
			end
		end
		if Config.FLASH_ON_SWITCH then
			flash.BackgroundTransparency = 0.6
			TweenService:Create(flash, TweenInfo.new(0.28), { BackgroundTransparency = 1 }):Play()
		end
		task.wait(0.06)
	end
	for si, s in ipairs(slots) do
		local list = s.templates
		if #list > 0 and changing[si] then
			if s.pool and #s.pool > 1 then
				-- tukar dengan avatar dari kumpulan (sudah dibuat sebelumnya)
				local nextE = s.pool[(outfitIdx - 1) % #s.pool + 1]
				if s.active and s.active ~= nextE then
					setRigActive(s.active.model, false, s.active.cf); setRigActive(s.active.refl, false, s.active.rcf)
				end
				setRigActive(nextE.model, true, nextE.cf); setRigActive(nextE.refl, true, nextE.rcf)
				s.active = nextE
				s.model, s.refl = nextE.model, nextE.refl
			else
				local tpl = templateFor(s, si, outfitIdx)
				local newModel = placeRig(tpl, s, false)
				local newRefl = placeRig(tpl, s, true)
				if s.model then s.model:Destroy() end
				if s.refl then s.refl:Destroy() end
				s.model, s.refl = newModel, newRefl
			end
		end
	end
end

if selection.change then
	statusLabel.Text = "Menyiapkan pakaian penari..."
	statusLabel.Visible = true
	buildPools()
	statusLabel.Visible = false
end
switchAll(true)

if selection.change then
	local secs = math.clamp(tonumber(selection.switchMode) or 2, 1, 4)
	while true do
		task.wait(math.max(secs - 0.06, 0.2))
		switchAll(true)
	end
end
