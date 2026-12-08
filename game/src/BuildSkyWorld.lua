--[[
ORNA KUY — Sky Mirror World builder
Jalankan SEKALI di Roblox Studio: View → Command Bar → tempel seluruh isi file ini → Enter.
(Aman dijalankan ulang: dunia lama dihapus lalu dibangun lagi. Bisa di-Undo dengan Ctrl+Z.)

Hasil:
- Lautan cermin biru (memantulkan langit + pantulan avatar & piano)
- Awan dinamis asli Roblox + barisan awan di horizon (ikut terpantul)
- Pencahayaan siang biru cerah seperti referensi
- OrnaStage (titik dance) + GrandPiano ditata otomatis kalau sudah di-import
]]

local S = {
	WATER_MODE = "terrain",            -- "terrain" = air asli Roblox (riak, kilau) | "mirror" = cermin datar
	WATER_Y = 0,                       -- tinggi permukaan air (kelipatan 4)
	TERRAIN_SIZE = 6144,               -- luas air terrain (sisanya disambung air cermin di kejauhan)
	TERRAIN_DEPTH = 12,
	WAVE_SIZE = 0.05,                  -- 0 = tenang total, 0.15 = berombak kecil
	WAVE_SPEED = 6,
	WATER_COLOR = Color3.fromRGB(28, 78, 170),
	WATER_TRANSPARENCY = 0.28,         -- makin besar = pantulan objek makin jelas
	WATER_REFLECTANCE = 0.55,          -- pantulan langit
	DEEP_COLOR = Color3.fromRGB(6, 22, 70),

	PIANO_OFFSET = Vector3.new(-6, 0, 14),  -- kanan belakang, ±4-5 langkah di belakang baris 4 5 6
	PIANO_YAW = 125,                   -- arah piano (derajat)
	PIANO_HEIGHT_STUDS = 5.6,          -- tinggi piano + tutup terbuka (avatar R15 ≈ 5)

	TREE_OFFSET = Vector3.new(18, 0, 64),  -- pohon sakura: kiri belakang, cukup jauh dari penari
	TREE_HEIGHT_STUDS = 36,              -- tinggi pohon (tajuk ±2x lebih lebar)
	TREE_YAW = 35,

	HORIZON_CLOUD_RADIUS = 900,
	HORIZON_CLOUD_COUNT = 28,
}

local ChangeHistoryService = game:GetService("ChangeHistoryService")
local Lighting = game:GetService("Lighting")
local Terrain = workspace.Terrain
pcall(function() ChangeHistoryService:SetWaypoint("Before ORNA Sky World") end)

local old = workspace:FindFirstChild("OrnaSkyWorld")
if old then
	-- selamatkan piano & pohon supaya tidak ikut terhapus saat build ulang
	for _, keep in ipairs({ "GrandPiano", "SakuraTree" }) do
		local m = old:FindFirstChild(keep)
		if m then m.Parent = workspace end
	end
	old:Destroy()
end
local world = Instance.new("Folder")
world.Name = "OrnaSkyWorld"
world:SetAttribute("WaterY", S.WATER_Y)
world.Parent = workspace

local function part(props, parent)
	local p = Instance.new("Part")
	p.Anchored = true
	p.TopSurface, p.BottomSurface = Enum.SurfaceType.Smooth, Enum.SurfaceType.Smooth
	for k, v in pairs(props) do p[k] = v end
	p.Parent = parent or world
	return p
end

pcall(function() workspace.StreamingEnabled = false end)

---------------------------------------------------------------------- baseplate
local bp = workspace:FindFirstChild("Baseplate")
if bp and bp:IsA("BasePart") then
	bp.Transparency, bp.CanCollide = 1, false
	local tex = bp:FindFirstChildOfClass("Texture")
	if tex then tex.Transparency = 1 end
end

for _, sp in ipairs(workspace:GetDescendants()) do
	if sp:IsA("SpawnLocation") then
		sp.Transparency, sp.CanCollide = 1, false
		for _, d in ipairs(sp:GetChildren()) do
			if d:IsA("Decal") or d:IsA("Texture") then d.Transparency = 1 end
		end
	end
end

---------------------------------------------------------------------- lighting
pcall(function() Lighting.Technology = Enum.Technology.Future end)
Lighting.ClockTime = 14
Lighting.GeographicLatitude = 10
Lighting.Brightness = 3
Lighting.Ambient = Color3.fromRGB(70, 90, 135)
Lighting.OutdoorAmbient = Color3.fromRGB(125, 155, 210)
Lighting.EnvironmentDiffuseScale = 1
Lighting.EnvironmentSpecularScale = 1
Lighting.GlobalShadows = true
Lighting.ExposureCompensation = 0.15
Lighting.FogEnd = 100000

for _, c in ipairs(Lighting:GetChildren()) do
	if c:IsA("Atmosphere") or c:IsA("Sky") or c:IsA("BloomEffect") or c:IsA("ColorCorrectionEffect")
		or c:IsA("SunRaysEffect") or c:IsA("DepthOfFieldEffect") then
		c:Destroy()
	end
end

local sky = Instance.new("Sky")
sky.SunAngularSize = 9
sky.StarCount = 0
sky.Parent = Lighting

local atm = Instance.new("Atmosphere")
atm.Density = 0.27
atm.Offset = 0.12
atm.Color = Color3.fromRGB(200, 225, 255)
atm.Decay = Color3.fromRGB(70, 120, 215)
atm.Glare = 0.25
atm.Haze = 1.1
atm.Parent = Lighting

local cc = Instance.new("ColorCorrectionEffect")
cc.Saturation = 0.28
cc.Contrast = 0.12
cc.Brightness = 0.02
cc.TintColor = Color3.fromRGB(222, 234, 255)
cc.Parent = Lighting

local bloom = Instance.new("BloomEffect")
bloom.Intensity = 0.55
bloom.Size = 32
bloom.Threshold = 1.4
bloom.Parent = Lighting

local rays = Instance.new("SunRaysEffect")
rays.Intensity = 0.04
rays.Spread = 0.6
rays.Parent = Lighting

---------------------------------------------------------------------- dynamic clouds
local clouds = Terrain:FindFirstChildOfClass("Clouds") or Instance.new("Clouds")
clouds.Cover = 0.52
clouds.Density = 0.72
clouds.Color = Color3.fromRGB(255, 255, 255)
clouds.Enabled = true
clouds.Parent = Terrain

---------------------------------------------------------------------- terrain water (asli)
local TILE = 2048
local N = 3 -- 7x7 tiles ≈ 14.000 studs
local terrainTiles = 0
if S.WATER_MODE == "terrain" then
	Terrain.WaterColor = Color3.fromRGB(24, 82, 175)
	Terrain.WaterReflectance = 1
	Terrain.WaterTransparency = 0.85
	Terrain.WaterWaveSize = S.WAVE_SIZE
	Terrain.WaterWaveSpeed = S.WAVE_SPEED
	local half, CH = S.TERRAIN_SIZE / 2, 512
	for x = -half, half - CH, CH do
		for z = -half, half - CH, CH do
			local c = Vector3.new(x + CH / 2, 0, z + CH / 2)
			Terrain:FillBlock(CFrame.new(c.X, S.WATER_Y - 4, c.Z), Vector3.new(CH, 40, CH), Enum.Material.Air)
			Terrain:FillBlock(CFrame.new(c.X, S.WATER_Y - S.TERRAIN_DEPTH / 2, c.Z),
				Vector3.new(CH, S.TERRAIN_DEPTH, CH), Enum.Material.Water)
		end
	end
	terrainTiles = math.floor(S.TERRAIN_SIZE / TILE / 2 + 0.5) -- tile cermin di dalam area terrain dilewati
end

---------------------------------------------------------------------- mirror ocean (kejauhan / mode mirror)
for ix = -N, N do
	for iz = -N, N do
		local insideTerrain = S.WATER_MODE == "terrain" and math.abs(ix) <= terrainTiles - 1 and math.abs(iz) <= terrainTiles - 1
		if not insideTerrain then
		part({
			Name = "Water",
			Size = Vector3.new(TILE, 1, TILE),
			CFrame = CFrame.new(ix * TILE, S.WATER_Y - 0.5, iz * TILE),
			Color = S.WATER_COLOR,
			Material = Enum.Material.SmoothPlastic,
			Transparency = S.WATER_TRANSPARENCY,
			Reflectance = S.WATER_REFLECTANCE,
			CastShadow = false,
			CanCollide = true,
		})
		end
		part({
			Name = "Deep",
			Size = Vector3.new(TILE, 1, TILE),
			CFrame = CFrame.new(ix * TILE, S.WATER_Y - 60, iz * TILE),
			Color = S.DEEP_COLOR,
			Material = Enum.Material.SmoothPlastic,
			CastShadow = false, CanCollide = false, CanQuery = false,
		})
	end
end

---------------------------------------------------------------------- horizon clouds (+ mirrored)
local function cloudBank(pos, mirrored)
	local p = part({
		Name = mirrored and "HorizonCloudReflection" or "HorizonCloud",
		Size = Vector3.new(260, 30, 120),
		CFrame = CFrame.lookAt(pos, Vector3.new(0, pos.Y, 0)),
		Transparency = 1, CanCollide = false, CanQuery = false, CastShadow = false,
	})
	local e = Instance.new("ParticleEmitter")
	e.Texture = "rbxasset://textures/particles/smoke_main.dds"
	e.Color = ColorSequence.new(Color3.fromRGB(255, 255, 255), Color3.fromRGB(225, 235, 255))
	e.LightEmission = 0.25
	e.LightInfluence = 0.6
	e.Size = NumberSequence.new({
		NumberSequenceKeypoint.new(0, 70), NumberSequenceKeypoint.new(0.5, 130), NumberSequenceKeypoint.new(1, 160),
	})
	e.Transparency = NumberSequence.new({
		NumberSequenceKeypoint.new(0, 1), NumberSequenceKeypoint.new(0.2, mirrored and 0.55 or 0.25),
		NumberSequenceKeypoint.new(0.8, mirrored and 0.6 or 0.3), NumberSequenceKeypoint.new(1, 1),
	})
	e.Lifetime = NumberRange.new(40, 60)
	e.Rate = 0.35
	e.Speed = NumberRange.new(0.5, 1.5)
	e.SpreadAngle = Vector2.new(180, 20)
	e.Rotation = NumberRange.new(0, 360)
	e.RotSpeed = NumberRange.new(-2, 2)
	e.Shape = Enum.ParticleEmitterShape.Box
	e.Parent = p
	e:Emit(12) -- langsung tampak saat Play
end

local rng = Random.new(7)
for i = 1, S.HORIZON_CLOUD_COUNT do
	local a = (i / S.HORIZON_CLOUD_COUNT) * math.pi * 2 + rng:NextNumber(-0.08, 0.08)
	local r = S.HORIZON_CLOUD_RADIUS + rng:NextNumber(-150, 200)
	local h = rng:NextNumber(30, 90)
	local x, z = math.cos(a) * r, math.sin(a) * r
	cloudBank(Vector3.new(x, S.WATER_Y + h, z), false)
	cloudBank(Vector3.new(x, S.WATER_Y - h, z), true)
end

---------------------------------------------------------------------- stage
local stage = workspace:FindFirstChild("OrnaStage", true)
if not stage then
	stage = part({
		Name = "OrnaStage",
		Size = Vector3.new(6, 0.2, 6),
		CFrame = CFrame.new(0, S.WATER_Y + 0.1, 0),
		Transparency = 1, CanCollide = true, CastShadow = false,
	}, workspace)
else
	stage.Position = Vector3.new(stage.Position.X, S.WATER_Y + stage.Size.Y / 2, stage.Position.Z)
	stage.Transparency = 1
end

---------------------------------------------------------------------- piano
local STYLE = {
	Body       = { Color3.fromRGB(5, 5, 6),     Enum.Material.SmoothPlastic, 0.04 },
	WhiteKeys  = { Color3.fromRGB(240, 236, 226), Enum.Material.SmoothPlastic, 0.05 },
	BlackKeys  = { Color3.fromRGB(12, 12, 12),  Enum.Material.SmoothPlastic, 0.05 },
	Gold       = { Color3.fromRGB(222, 170, 80), Enum.Material.Metal, 0.1 },
	Soundboard = { Color3.fromRGB(196, 150, 95), Enum.Material.Wood, 0 },
	Plate      = { Color3.fromRGB(190, 140, 62), Enum.Material.Metal, 0.05 },
	Strings    = { Color3.fromRGB(205, 205, 212), Enum.Material.Metal, 0.2 },
	Felt       = { Color3.fromRGB(110, 10, 18),  Enum.Material.Fabric, 0 },
	Cushion    = { Color3.fromRGB(10, 10, 10),   Enum.Material.Leather, 0 },
}

local piano
for _, inst in ipairs(workspace:GetDescendants()) do
	if inst:IsA("BasePart") and inst.Name == "Piano_Body" then
		piano = inst:FindFirstAncestorWhichIsA("Model")
		break
	end
end

if piano then
	piano.Name = "GrandPiano"
	-- warna & material per bagian
	for _, p in ipairs(piano:GetDescendants()) do
		if p:IsA("BasePart") then
			local key = p.Name:gsub("^Piano_", ""):gsub("^Refl_", "")
			local st = STYLE[key]
			if st then
				p.Color, p.Material, p.Reflectance = st[1], st[2], st[3]
				local sa = p:FindFirstChildOfClass("SurfaceAppearance")
				if sa then sa:Destroy() end
				if p:IsA("MeshPart") then p.TextureID = "" end
			end
			p.Anchored = true
			p.CanCollide = not p.Name:find("^Refl_")
			if p.Name:find("^Refl_") then p.CastShadow = false; p.CanQuery = false end
		end
	end

	-- skala berdasarkan tinggi bagian atas air (Piano_*)
	local function bounds(prefix)
		local minY, maxY = math.huge, -math.huge
		for _, p in ipairs(piano:GetDescendants()) do
			if p:IsA("BasePart") and p.Name:find("^" .. prefix) then
				local cf, sz = p.CFrame, p.Size
				for _, sx in ipairs({ -1, 1 }) do for _, sy in ipairs({ -1, 1 }) do for _, sz2 in ipairs({ -1, 1 }) do
					local y = (cf * Vector3.new(sx * sz.X / 2, sy * sz.Y / 2, sz2 * sz.Z / 2)).Y
					minY, maxY = math.min(minY, y), math.max(maxY, y)
				end end end
			end
		end
		return minY, maxY
	end
	local y0, y1 = bounds("Piano_")
	if y1 > y0 then
		piano:ScaleTo(piano:GetScale() * (S.PIANO_HEIGHT_STUDS / (y1 - y0)))
	end

	-- posisikan: dasar Piano_ tepat di permukaan air
	local target = stage.CFrame * CFrame.new(S.PIANO_OFFSET)
	local pivot = piano:GetPivot()
	piano:PivotTo(CFrame.new(target.Position.X, pivot.Y, target.Position.Z) * CFrame.Angles(0, math.rad(S.PIANO_YAW), 0) * pivot.Rotation)
	y0 = bounds("Piano_")
	piano:PivotTo(piano:GetPivot() + Vector3.new(0, S.WATER_Y - y0, 0))
	piano.Parent = world
	print("[ORNA] GrandPiano ditata.")
else
	warn("[ORNA] GrandPiano belum ada. Import GrandPiano.fbx dulu (3D Importer), lalu jalankan script ini lagi.")
end

---------------------------------------------------------------------- sakura
local tree
for _, inst in ipairs(workspace:GetDescendants()) do
	if inst:IsA("BasePart") and (inst.Name == "Sakura_Trunk" or inst.Name == "Sakura_Bark") then
		tree = inst:FindFirstAncestorWhichIsA("Model"); break
	end
end
if tree then
	tree.Name = "SakuraTree"
	local PINK = {
		Sakura_Blossom1 = Color3.fromRGB(255, 176, 204),
		Sakura_Blossom2 = Color3.fromRGB(246, 148, 186),
		Sakura_Blossom3 = Color3.fromRGB(255, 206, 222),
		Sakura_Blossom4 = Color3.fromRGB(252, 160, 194),
		Sakura_Blossom5 = Color3.fromRGB(250, 190, 214),
		Sakura_Blossom6 = Color3.fromRGB(255, 220, 232),
	}
	for _, p in ipairs(tree:GetDescendants()) do
		if p:IsA("BasePart") then
			local key = p.Name:gsub("^Refl_", "")
			local isRefl = p.Name:find("^Refl_") ~= nil
			if PINK[key] == nil and key:find("^Sakura_") then
				p.Color, p.Material = Color3.fromRGB(62, 42, 34), Enum.Material.Wood
			elseif PINK[key] then
				p.Color, p.Material = PINK[key], Enum.Material.SmoothPlastic
				pcall(function() p.DoubleSided = true end)
			end
			local sa = p:FindFirstChildOfClass("SurfaceAppearance"); if sa then sa:Destroy() end
			if p:IsA("MeshPart") then p.TextureID = "" end
			p.Anchored, p.CanCollide, p.CanQuery = true, false, false
			if isRefl then p.CastShadow = false end
		end
	end
	local function boundsOf(match)
		local mn, mx = Vector3.new(math.huge, math.huge, math.huge), Vector3.new(-math.huge, -math.huge, -math.huge)
		for _, p in ipairs(tree:GetDescendants()) do
			if p:IsA("BasePart") and match(p.Name) then
				local cf, sz = p.CFrame, p.Size
				for _, sx in ipairs({ -1, 1 }) do for _, sy in ipairs({ -1, 1 }) do for _, sz2 in ipairs({ -1, 1 }) do
					local v = cf * Vector3.new(sx * sz.X / 2, sy * sz.Y / 2, sz2 * sz.Z / 2)
					mn = Vector3.new(math.min(mn.X, v.X), math.min(mn.Y, v.Y), math.min(mn.Z, v.Z))
					mx = Vector3.new(math.max(mx.X, v.X), math.max(mx.Y, v.Y), math.max(mx.Z, v.Z))
				end end end
			end
		end
		return mn, mx
	end
	local above = function(n) return n:find("^Sakura_") ~= nil end
	local mn, mx = boundsOf(above)
	if mx.Y > mn.Y then tree:ScaleTo(tree:GetScale() * (S.TREE_HEIGHT_STUDS / (mx.Y - mn.Y))) end
	local target = stage.CFrame * CFrame.new(S.TREE_OFFSET)
	local pv = tree:GetPivot()
	tree:PivotTo(CFrame.new(target.Position.X, pv.Y, target.Position.Z) * CFrame.Angles(0, math.rad(S.TREE_YAW), 0) * pv.Rotation)
	mn = boundsOf(above)
	tree:PivotTo(tree:GetPivot() + Vector3.new(0, S.WATER_Y - mn.Y, 0))
	tree.Parent = world
	-- info tajuk untuk kelopak gugur (dipakai script showcase)
	local bmn, bmx = boundsOf(function(n) return n:find("^Sakura_Blossom") ~= nil end)
	world:SetAttribute("PetalMin", bmn)
	world:SetAttribute("PetalMax", bmx)
	print("[ORNA] SakuraTree ditata.")
else
	warn("[ORNA] SakuraTree belum ada. Import SakuraTree.fbx dulu, lalu jalankan script ini lagi.")
end

pcall(function() ChangeHistoryService:SetWaypoint("ORNA Sky World") end)
print("[ORNA] Sky Mirror World selesai dibangun.")
