--[[ ORNA KUY — pilihan lokasi ("studio")
Lokasi yang tidak dipakai tidak pernah tampil (disimpan di ServerStorage / tidak dibangun), jadi tetap ringan.
  ocean  = Lautan Piano (dunia bawaan di Workspace)
  garage = Garasi Malam (dibangun script saat dipilih; mobil dari model impor "GarageCars" kalau ada)
]]
local Lighting = game:GetService("Lighting")
local ServerStorage = game:GetService("ServerStorage")

local Locations = {}
Locations.LIST = {
	{ key = "ocean", name = "Lautan Piano" },
	{ key = "garage", name = "Garasi Malam" },
}

local OCEAN_NAMES = { "OrnaSkyWorld", "GrandPiano", "SakuraTree" }
local CAR_MODEL_NAME = "GarageCars"
local applied = nil

local function hiddenFolder()
	local f = ServerStorage:FindFirstChild("OrnaHiddenWorld")
	if not f then
		f = Instance.new("Folder")
		f.Name = "OrnaHiddenWorld"
		f.Parent = ServerStorage
	end
	return f
end

-- model mobil impor: nama apa pun yang diawali "GarageCars" (mis. "GarageCars tekstur asli"),
-- atau model mana saja yang berisi part bernama CarA_... / CarB_...
local function isCarModel(m)
	if not (m:IsA("Model") or m:IsA("Folder")) then return false end
	if m.Name:find("^" .. CAR_MODEL_NAME) then return true end
	for _, d in ipairs(m:GetDescendants()) do
		if d:IsA("BasePart") and (d.Name:find("^CarA_") or d.Name:find("^CarB_")) then return true end
	end
	return false
end

local function scanCars(container)
	for _, ch in ipairs(container:GetChildren()) do
		if ch.Name ~= "OrnaLocationActive" and isCarModel(ch) then return ch end
	end
	return nil
end

-- simpan model mobil impor di ServerStorage supaya tidak muncul di lokasi lain
function Locations.init()
	local cars = scanCars(workspace)
	if cars then cars.Parent = hiddenFolder() end
	for _, ch in ipairs(workspace:GetChildren()) do
		if (ch:IsA("Model") or ch:IsA("Folder")) and ch.Name:find("^GarageWorld") then ch.Parent = hiddenFolder() end
	end
end

local function findCars()
	return scanCars(hiddenFolder()) or scanCars(ServerStorage) or scanCars(workspace)
end

local function hideOcean()
	local hf = hiddenFolder()
	for _, n in ipairs(OCEAN_NAMES) do
		local o = workspace:FindFirstChild(n, true)
		if o then o.Parent = hf end
	end
	for _, ch in ipairs(workspace:GetChildren()) do
		if (ch:IsA("Model") or ch:IsA("Folder")) and ch.Name ~= "OrnaShowcase" then
			local p = ch:FindFirstChildWhichIsA("BasePart", true)
			if p and (p.Name:find("^Piano_") or p.Name:find("^Sakura_")) then ch.Parent = hf end
		end
	end
	pcall(function() workspace.Terrain:Clear() end)
	for _, c in ipairs(workspace.Terrain:GetChildren()) do
		if c:IsA("Clouds") then c.Enabled = false end
	end
end

local function clearLighting()
	for _, c in ipairs(Lighting:GetChildren()) do
		if c:IsA("Sky") or c:IsA("Atmosphere") or c:IsA("PostEffect") then c:Destroy() end
	end
end

---------------------------------------------------------------------
-- alat bantu bangun
---------------------------------------------------------------------
local function new(class, props, parent)
	local o = Instance.new(class)
	for k, v in pairs(props) do o[k] = v end
	o.Parent = parent
	return o
end

-- cermin terhadap bidang lantai y = Y (untuk pantulan aspal basah)
local function mirrorCF(cf, Y)
	local x, y, z, r00, r01, r02, r10, r11, r12, r20, r21, r22 = cf:GetComponents()
	return CFrame.new(x, 2 * Y - y, z, r00, -r01, r02, -r10, r11, -r12, r20, -r21, r22)
end

local function mirrorPart(p, Y, parent)
	local c = p:Clone()
	for _, ch in ipairs(c:GetChildren()) do ch:Destroy() end
	c.CFrame = mirrorCF(p.CFrame, Y)
	c.CastShadow = false
	c.Name = "Refl_" .. p.Name
	c.Parent = parent
	return c
end

local function graffiti(parent, cf, w, h, text, color, font, rot)
	local board = new("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
		Size = Vector3.new(w, h, 0.05), CFrame = cf, Name = "Graffiti" }, parent)
	local g = new("SurfaceGui", { Face = Enum.NormalId.Front, PixelsPerStud = 24, LightInfluence = 0.55, Brightness = 1.2,
		SizingMode = Enum.SurfaceGuiSizingMode.PixelsPerStud }, board)
	new("TextLabel", { Size = UDim2.fromScale(1, 1), BackgroundTransparency = 1, Text = text, TextScaled = true,
		Font = font or Enum.Font.PermanentMarker, TextColor3 = color, TextStrokeTransparency = 0.35,
		TextStrokeColor3 = Color3.fromRGB(20, 10, 25), Rotation = rot or 0 }, g)
	return board
end

local function stripes(part, face)
	local g = new("SurfaceGui", { Face = face, PixelsPerStud = 20, LightInfluence = 1,
		SizingMode = Enum.SurfaceGuiSizingMode.PixelsPerStud }, part)
	local f = new("Frame", { Size = UDim2.fromScale(1, 1), BorderSizePixel = 0, BackgroundColor3 = Color3.new(1, 1, 1) }, g)
	local keys, n = {}, 9
	local Y, B = Color3.fromRGB(235, 185, 20), Color3.fromRGB(18, 18, 18)
	for i = 0, n - 1 do
		local c = (i % 2 == 0) and Y or B
		table.insert(keys, ColorSequenceKeypoint.new(i / n, c))
		table.insert(keys, ColorSequenceKeypoint.new(math.min((i + 1) / n - 0.001, 1), c))
	end
	keys[#keys] = ColorSequenceKeypoint.new(1, keys[#keys].Value)
	new("UIGradient", { Color = ColorSequence.new(keys), Rotation = 45 }, f)
end

---------------------------------------------------------------------
-- mobil
---------------------------------------------------------------------
local CAR_STYLE = {
	Body = function(p, car)
		-- model bertekstur (SurfaceAppearance / TextureID dari impor): biarkan tekstur aslinya
		if p:FindFirstChildOfClass("SurfaceAppearance") or (p:IsA("MeshPart") and p.TextureID ~= "") then return end
		p.Material = Enum.Material.SmoothPlastic; p.Color = car.paint; p.Reflectance = 0.28
	end,
	Glass = function(p) p.Material = Enum.Material.Glass; p.Color = Color3.fromRGB(8, 9, 12); p.Reflectance = 0.35 end,
	Black = function(p) p.Material = Enum.Material.Plastic; p.Color = Color3.fromRGB(16, 16, 19) end,
	Tire = function(p) p.Material = Enum.Material.Rubber; p.Color = Color3.fromRGB(18, 18, 18) end,
	Rim = function(p, car) p.Material = Enum.Material.Metal; p.Color = car.rim end,
	Head = function(p) p.Material = Enum.Material.Neon; p.Color = Color3.fromRGB(255, 244, 225) end,
	Tail = function(p) p.Material = Enum.Material.Neon; p.Color = Color3.fromRGB(255, 25, 30) end,
	Glow = function(p, car) p.Material = Enum.Material.Neon; p.Color = car.glow end,
	Accent = function(p, car) p.Material = Enum.Material.SmoothPlastic; p.Color = car.accent end,
}

local CAR_LENGTH = 13.5 -- studs (mobil ±4.6 m; avatar R15 ±5 studs ≈ 1,75 m) (avatar R15 ±5 studs)

local function headlightBeam(parent, from, dir, model)
	-- bidang sorot dihapus (terlihat aneh); cukup cahaya lampu + kilau neon
end

local function placeImportedCar(src, prefix, car, target, parent)
	local m = Instance.new("Model")
	m.Name = prefix
	local body, head
	local minY = math.huge
	for _, d in ipairs(src:GetDescendants()) do
		if d:IsA("BasePart") then
			local refl = false -- lantai garasi kini padat: salinan pantulan tidak dipakai
			local own = d.Name:find("^" .. prefix .. "_")
			if own then
				local c = d:Clone()
				for _, ch in ipairs(c:GetChildren()) do if not ch:IsA("SurfaceAppearance") then ch:Destroy() end end
				c.Anchored, c.CanCollide, c.CanQuery = true, false, false
				local key = c.Name:match("_(%a+)$")
				if CAR_STYLE[key] then CAR_STYLE[key](c, car) end
				if refl then c.CastShadow = false end
				c.Parent = m
				if own then
					minY = math.min(minY, c.Position.Y - c.Size.Y / 2)
					if key == "Body" then body = c elseif key == "Head" then head = c end
				end
			end
		end
	end
	if not body then m:Destroy() return nil end
	local fwd = head and (head.Position - body.Position) * Vector3.new(1, 0, 1) or Vector3.new(0, 0, -1)
	if fwd.Magnitude < 0.01 then fwd = Vector3.new(0, 0, -1) end
	local ground = Vector3.new(body.Position.X, minY, body.Position.Z)
	m.WorldPivot = CFrame.lookAt(ground, ground + fwd.Unit)
	m.Parent = parent
	local _, size = m:GetBoundingBox()
	local len = math.max(size.X, size.Z)
	if len > 0 then m:ScaleTo(m:GetScale() * CAR_LENGTH / len) end
	m:PivotTo(target)
	return m
end

local function placeBlockCar(car, target, parent, Y)
	-- cadangan kalau model mobil belum diimpor: mobil sederhana dari part
	local m = new("Model", { Name = "BlockCar" }, parent)
	local function part(size, cf, color, mat, refl)
		local p = new("Part", { Anchored = true, CanCollide = false, CanQuery = false, Size = size, CFrame = target * cf,
			Color = color, Material = mat or Enum.Material.SmoothPlastic, Reflectance = refl or 0 }, m)
		mirrorPart(p, Y, m)
		return p
	end
	part(Vector3.new(6, 2.4, 15), CFrame.new(0, 2.0, 0), car.paint, nil, 0.2)
	part(Vector3.new(5.2, 1.9, 6.5), CFrame.new(0, 4.1, 1.2), Color3.fromRGB(8, 9, 12), Enum.Material.Glass, 0.3)
	for _, z in ipairs({ -4.8, 4.6 }) do
		for _, x in ipairs({ -2.9, 2.9 }) do
			local w = part(Vector3.new(0.9, 2.5, 2.5), CFrame.new(x, 1.25, z) * CFrame.Angles(0, 0, math.pi / 2), Color3.fromRGB(18, 18, 18))
			w.Shape = Enum.PartType.Cylinder
		end
	end
	local hl = part(Vector3.new(4.6, 0.5, 0.2), CFrame.new(0, 2.3, -7.5), Color3.fromRGB(255, 244, 225), Enum.Material.Neon)
	new("SpotLight", { Face = Enum.NormalId.Front, Range = 45, Angle = 55, Brightness = 5 }, hl)
	headlightBeam(hl, hl.Position - target.RightVector * 1.8, target.LookVector, m)
	headlightBeam(hl, hl.Position + target.RightVector * 1.8, target.LookVector, m)
	local g = part(Vector3.new(6.2, 0.15, 13), CFrame.new(0, 0.35, 0), car.glow, Enum.Material.Neon)
	new("PointLight", { Range = 16, Brightness = 4, Color = car.glow }, g)
	return m
end

---------------------------------------------------------------------
-- GARASI MALAM
---------------------------------------------------------------------
local WORLD_NAME = "GarageWorld"

local function findWorld()
	for _, c in ipairs({ hiddenFolder(), ServerStorage, workspace }) do
		for _, ch in ipairs(c:GetChildren()) do
			if (ch:IsA("Model") or ch:IsA("Folder")) and ch.Name:find("^" .. WORLD_NAME) then return ch end
		end
	end
	return nil
end

-- tempatkan model bangunan hasil impor memakai penanda Ref_O / Ref_B (10 studs ke belakang) / Ref_R (10 studs ke kanan)
local function placeWorld(src, stageFlat, parent)
	local m = src:Clone()
	m.Name = "World"
	local function find(n) for _, d in ipairs(m:GetDescendants()) do if d:IsA("BasePart") and d.Name == n then return d end end end
	local o, b, r = find("Ref_O"), find("Ref_B"), find("Ref_R")
	if not (o and b and r) then m:Destroy() return nil end
	local po, back, right = o.Position, (b.Position - o.Position), (r.Position - o.Position)
	local scale = 10 / back.Magnitude
	local up = right.Unit:Cross(back.Unit)
	if up.Y < 0 then up = -up end
	m.Parent = parent
	if m:IsA("Folder") then
		local mm = Instance.new("Model"); mm.Name = "World"
		for _, ch in ipairs(m:GetChildren()) do ch.Parent = mm end
		m:Destroy(); m = mm; m.Parent = parent
	end
	m.WorldPivot = CFrame.fromMatrix(po, right.Unit, up)
	m:ScaleTo(m:GetScale() * scale)
	m:PivotTo(CFrame.fromMatrix(stageFlat.Position, -stageFlat.RightVector, stageFlat.UpVector))
	for _, d in ipairs(m:GetDescendants()) do
		if d:IsA("BasePart") then
			d.Anchored, d.CanQuery = true, false
			d.CanCollide = d.Name == "World_Floor"
			if d.Name:find("^Ref_") then d:Destroy()
			elseif d.Name == "World_City" then
				d.CastShadow = false
				local tex = d:IsA("MeshPart") and d.TextureID or ""
				if tex ~= "" then
					-- sisi part yang menghadap kamera
					local look = stageFlat.LookVector
					local best, bestDot = Enum.NormalId.Front, -2
					for _, nid in ipairs(Enum.NormalId:GetEnumItems()) do
						local dir = d.CFrame:VectorToWorldSpace(Vector3.FromNormalId(nid))
						if dir:Dot(look) > bestDot then best, bestDot = nid, dir:Dot(look) end
					end
					local g = new("SurfaceGui", { Face = best, LightInfluence = 0, Brightness = 1.15, SizingMode = Enum.SurfaceGuiSizingMode.PixelsPerStud, PixelsPerStud = 4 }, d)
					new("ImageLabel", { Size = UDim2.fromScale(1, 1), BackgroundTransparency = 1, Image = tex }, g)
					d.Transparency = 1
				end
			elseif d.Name:find("^Wet_") then
				d.Material = Enum.Material.SmoothPlastic; d.Color = Color3.fromRGB(34, 33, 38)
				d.Reflectance = 0.14; d.CastShadow = false
			end
		end
	end
	return m
end

-- cahaya lembut di lantai (tanpa sudut kotak): lapisan kapsul bertumpuk + gradasi memudar
local function softGlow(parent, cf, sx, sz, color, strength, fadeAlong)
	local p = new("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
		Size = Vector3.new(sx, 0.05, sz), CFrame = cf }, parent)
	local g = new("SurfaceGui", { Face = Enum.NormalId.Top, LightInfluence = 0, Brightness = strength or 1.5,
		SizingMode = Enum.SurfaceGuiSizingMode.PixelsPerStud, PixelsPerStud = 12 }, p)
	local layers = 6
	for k = 1, layers do
		local t = k / layers
		local f = new("Frame", { AnchorPoint = Vector2.new(0.5, 0.5), Position = UDim2.fromScale(0.5, 0.5),
			Size = UDim2.fromScale(t, fadeAlong and (0.4 + 0.6 * t) or t), BackgroundColor3 = color,
			BackgroundTransparency = 1 - 0.16, BorderSizePixel = 0 }, g)
		new("UICorner", { CornerRadius = UDim.new(0.5, 0) }, f)
		if fadeAlong then
			new("UIGradient", { Rotation = 90, Transparency = NumberSequence.new({ NumberSequenceKeypoint.new(0, 1),
				NumberSequenceKeypoint.new(0.3, 0.4), NumberSequenceKeypoint.new(0.7, 0.5), NumberSequenceKeypoint.new(1, 1) }) }, f)
		end
	end
	return p
end

local function carLights(m, target, car, parent)
	-- lampu depan menyorot ke lantai di depan mobil (tidak menyilaukan penari) + lampu bawah neon lembut
	local cf, size = m:GetBoundingBox()
	local len, wid = math.max(size.X, size.Z), math.min(size.X, size.Z)
	local f, rt, upv = target.LookVector, target.RightVector, target.UpVector
	local base = target.Position
	local rot = target - target.Position
	for _, s in ipairs({ -1, 1 }) do
		local p = base + f * (len / 2 - 0.7) + rt * s * wid * 0.32 + upv * 2.0
		local aim = (f - upv * 0.32).Unit
		local holder = new("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
			Size = Vector3.new(0.2, 0.2, 0.2), CFrame = CFrame.lookAt(p, p + aim) }, parent)
		-- cahaya lampu sungguhan (pudar alami di aspal), tanpa bentuk tempelan
		new("SpotLight", { Face = Enum.NormalId.Front, Range = 34, Angle = 56, Brightness = 6, Color = Color3.fromRGB(255, 240, 220), Shadows = true }, holder)
		new("PointLight", { Range = 3, Brightness = 2, Color = Color3.fromRGB(255, 240, 220) }, holder)
	end
	-- garis neon tipis tepat di bawah tepi bodi
	local function strip(center, sizeV)
		return new("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Material = Enum.Material.Neon,
			Color = car.glow, Size = sizeV, CFrame = CFrame.new(center) * rot }, parent)
	end
	for _, s in ipairs({ -1, 1 }) do
		strip(base + rt * s * (wid / 2 - 0.15) + upv * 0.18, Vector3.new(0.12, 0.06, len * 0.8))
	end
	strip(base + f * (len / 2 - 0.4) + upv * 0.18, Vector3.new(wid * 0.8, 0.06, 0.12))
	strip(base - f * (len / 2 - 0.4) + upv * 0.18, Vector3.new(wid * 0.8, 0.06, 0.12))
	-- pendar bawah mobil memakai cahaya sungguhan: panel tak terlihat di bawah bodi yang menyinari aspal ke bawah
	-- (cahaya permukaan memudar halus di tepi, tidak ada sudut kotak)
	local panel = new("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
		Size = Vector3.new(wid * 0.8, 0.1, len * 0.8), CFrame = rot + base + upv * 0.55 }, parent)
	new("SurfaceLight", { Face = Enum.NormalId.Bottom, Range = 5, Angle = 120, Brightness = 9, Color = car.glow, Shadows = false }, panel)
	for _, sx in ipairs({ -1, 1 }) do
		for _, sz in ipairs({ -1, 1 }) do
			local lp = new("Part", { Anchored = true, CanCollide = false, CanQuery = false, CastShadow = false, Transparency = 1,
				Size = Vector3.new(0.2, 0.2, 0.2), CFrame = CFrame.new(base + rt * sx * (wid / 2 - 0.3) + f * sz * len * 0.3 + upv * 0.3) }, parent)
			new("PointLight", { Range = 5.5, Brightness = 4, Color = car.glow, Shadows = false }, lp)
		end
	end
end

local function buildGarage(stageFlat)
	local Y = stageFlat.Position.Y
	local model = new("Model", { Name = "OrnaLocationActive" }, nil)
	local deco = new("Folder", { Name = "Deco" }, model)
	-- koordinat dari sudut kamera: cx = kanan layar, back = menjauhi kamera (penari di sekitar back 0)
	local function L(cx, y, back, yawDeg)
		return stageFlat * CFrame.new(-cx, y, back) * CFrame.Angles(0, math.rad(yawDeg or 0), 0)
	end
	local function P(size, cf, color, mat, props)
		local p = new("Part", { Anchored = true, CanCollide = false, CanQuery = false, Size = size, CFrame = cf,
			Color = color, Material = mat or Enum.Material.Concrete }, deco)
		if props then for k, v in pairs(props) do p[k] = v end end
		return p
	end
	local function boxXYZ(x0, x1, b0, b1, z0, z1, color, mat)
		return P(Vector3.new(x1 - x0, z1 - z0, b1 - b0), L((x0 + x1) / 2, (z0 + z1) / 2, (b0 + b1) / 2), color, mat)
	end

	-- 1) bangunan bertekstur (impor GarageWorld.fbx); kalau belum diimpor -> versi sederhana dari part
	local worldSrc = findWorld()
	local world = worldSrc and placeWorld(worldSrc, stageFlat, model)
	if not world then
		local C = Color3.fromRGB(70, 68, 72)
		boxXYZ(-70, 70, -40, 70, -1, 0, Color3.fromRGB(40, 40, 44), Enum.Material.Asphalt).CanCollide = true
		boxXYZ(-40, -12, 24, 25.5, 0, 16, C); boxXYZ(-12, 44, 24, 25.5, 0, 12, C); boxXYZ(-41.5, -40, -12, 25.5, 0, 16, C)
		boxXYZ(-41.5, -11.5, 2, 25.5, 16, 17.6, Color3.fromRGB(55, 53, 57)); boxXYZ(-41.5, -12, 2, 3.4, 14.6, 16, C)
		for _, pc in ipairs({ { -27, 3.6 }, { -12.8, 22.8 } }) do boxXYZ(pc[1] - 1.2, pc[1] + 1.2, pc[2] - 1.2, pc[2] + 1.2, 0, 16, Color3.fromRGB(90, 88, 90)) end
		graffiti(deco, L(0, 6, 23.9), 19, 8, "ORNA", Color3.fromRGB(235, 228, 240))
	end

	-- 2) lampu: tabung plafon, neon merah, lampu jalan, papan EXIT
	for _, cx in ipairs({ -34, -24, -15 }) do
		for _, back in ipairs({ 8, 19 }) do
			local tube = P(Vector3.new(6, 0.3, 0.3), L(cx, 15.75, back), Color3.fromRGB(235, 240, 255), Enum.Material.Neon, { CastShadow = false })
			new("SurfaceLight", { Face = Enum.NormalId.Bottom, Range = 20, Brightness = 1.6, Angle = 120, Color = Color3.fromRGB(225, 232, 255) }, tube)
			P(Vector3.new(6.4, 0.25, 0.7), L(cx, 16.0, back), Color3.fromRGB(60, 60, 64), Enum.Material.Metal, { CastShadow = false })
		end
	end
	for _, nn in ipairs({ { -25.6, 9, 3.6 }, { -11.4, 9, 22.8 }, { -31, 13.4, 23.7 } }) do
		local horiz = nn[3] > 23
		local neon = P(horiz and Vector3.new(4.5, 0.25, 0.25) or Vector3.new(0.25, 5, 0.25), L(nn[1], nn[2], nn[3]),
			Color3.fromRGB(255, 25, 55), Enum.Material.Neon, { CastShadow = false })
		new("PointLight", { Range = 16, Brightness = 2.2, Color = Color3.fromRGB(255, 40, 70) }, neon)
	end
	local pole = P(Vector3.new(0.6, 26, 0.6), L(40, 13, 22), Color3.fromRGB(120, 122, 126), Enum.Material.Metal)
	P(Vector3.new(0.4, 0.4, 5), L(40, 26, 19.6), Color3.fromRGB(120, 122, 126), Enum.Material.Metal)
	local lamp = P(Vector3.new(1.4, 0.45, 2.2), L(40, 25.7, 17), Color3.fromRGB(240, 245, 255), Enum.Material.Neon, { CastShadow = false })
	new("SpotLight", { Face = Enum.NormalId.Bottom, Range = 60, Angle = 80, Brightness = 2.5, Color = Color3.fromRGB(220, 230, 255), Shadows = true }, lamp)
	local exitSign = P(Vector3.new(3.6, 1.2, 0.35), L(-39.7, 13, 10) * CFrame.Angles(0, math.rad(-90), 0), Color3.fromRGB(20, 150, 60), Enum.Material.Neon)
	graffiti(deco, exitSign.CFrame * CFrame.new(0, 0, -0.2), 3.2, 1.0, "EXIT", Color3.new(1, 1, 1), Enum.Font.GothamBlack)
	new("PointLight", { Range = 8, Brightness = 1.5, Color = Color3.fromRGB(60, 255, 120) }, exitSign)

	-- 3) pagar kawat di atas dinding kanan + tanaman merambat
	local FENCE = Color3.fromRGB(62, 64, 70)
	for cx = -12, 44, 7 do P(Vector3.new(0.3, 8.4, 0.3), L(cx, 16.6, 24.75), FENCE, Enum.Material.Metal) end
	P(Vector3.new(56, 0.25, 0.25), L(16, 20.7, 24.75), FENCE, Enum.Material.Metal)
	for i = 0, 34 do
		local cx = -11.2 + i * 1.6
		P(Vector3.new(0.06, 11.3, 0.06), L(cx, 16.5, 24.75) * CFrame.Angles(0, 0, math.rad(45)), FENCE, Enum.Material.Metal, { CastShadow = false })
		P(Vector3.new(0.06, 11.3, 0.06), L(cx, 16.5, 24.75) * CFrame.Angles(0, 0, math.rad(-45)), FENCE, Enum.Material.Metal, { CastShadow = false })
	end
	for i, sv in ipairs({ { -7, 12.6 }, { 12, 12.7 }, { 37, 12.6 }, { 43, 12.6 }, { -20, 17.6 }, { -36, 17.7 } }) do
		P(Vector3.new(3.5 + i % 3, 1.3, 1.8), L(sv[1], sv[2], 24.2), Color3.fromRGB(32, 46, 28), Enum.Material.Grass, { Shape = Enum.PartType.Ball })
		P(Vector3.new(0.25, 3.5, 0.25), L(sv[1] + 0.6, sv[2] - 2, 23.85), Color3.fromRGB(30, 44, 26), Enum.Material.Grass)
	end

	-- 4) detail dinding: pipa, talang, panel listrik, APAR, ventilasi, CCTV, papan parkir
	local PIPE = Color3.fromRGB(84, 88, 92)
	P(Vector3.new(28, 0.6, 0.6), L(-26, 15.7, 23.4), PIPE, Enum.Material.Metal, { Shape = Enum.PartType.Cylinder })
	for _, cx in ipairs({ -39.2, 13.5, 42.5 }) do
		local h = cx < -12 and 15.5 or 11.5
		P(Vector3.new(h, 0.55, 0.55), L(cx, h / 2, 23.45) * CFrame.Angles(0, 0, math.pi / 2), PIPE, Enum.Material.Metal, { Shape = Enum.PartType.Cylinder })
		for yy = 2, h - 1, 3 do P(Vector3.new(0.8, 0.2, 0.7), L(cx, yy, 23.55), Color3.fromRGB(55, 57, 60), Enum.Material.Metal) end
	end
	P(Vector3.new(3.2, 4.4, 0.7), L(38.4, 5.2, 23.5), Color3.fromRGB(110, 114, 110), Enum.Material.Metal)
	P(Vector3.new(0.18, 0.18, 0.1), L(39.6, 6.9, 23.1), Color3.fromRGB(40, 255, 90), Enum.Material.Neon, { CastShadow = false })
	P(Vector3.new(1.6, 2.2, 0.6), L(41.3, 4.4, 23.55), Color3.fromRGB(140, 140, 132), Enum.Material.Metal)
	P(Vector3.new(1.8, 3.0, 0.9), L(-21, 3, 23.4), Color3.fromRGB(150, 18, 18), Enum.Material.SmoothPlastic)
	P(Vector3.new(2.2, 0.6, 0.6), L(-21, 2.9, 23.0) * CFrame.Angles(0, 0, math.pi / 2), Color3.fromRGB(200, 25, 25), Enum.Material.SmoothPlastic, { Shape = Enum.PartType.Cylinder })
	local cam1 = P(Vector3.new(0.7, 0.7, 1.6), L(-25.4, 14, 2.1) * CFrame.Angles(math.rad(-25), math.rad(-30), 0), Color3.fromRGB(215, 215, 215), Enum.Material.SmoothPlastic)
	P(Vector3.new(0.12, 0.12, 0.1), cam1.CFrame * CFrame.new(0.2, 0.2, -0.82), Color3.fromRGB(255, 20, 20), Enum.Material.Neon, { CastShadow = false })
	P(Vector3.new(0.25, 8, 0.25), L(-17, 4, 21.5), Color3.fromRGB(140, 140, 145), Enum.Material.Metal)
	local pSign = P(Vector3.new(2.2, 2.2, 0.12), L(-17, 9, 21.5), Color3.fromRGB(25, 70, 170), Enum.Material.SmoothPlastic)
	graffiti(deco, pSign.CFrame * CFrame.new(0, 0, -0.07), 1.8, 1.8, "P", Color3.new(1, 1, 1), Enum.Font.GothamBlack)

	-- 5) aset kecil lantai: garis parkir, panah, stopper, kerucut, ban, palet, drum, sampah, daun, noda oli, tutup got
	for _, cx in ipairs({ -17, -3, 3, 17 }) do
		P(Vector3.new(0.3, 0.02, 15), L(cx, 0.01, 15), Color3.fromRGB(175, 175, 170), Enum.Material.SmoothPlastic, { CastShadow = false, Transparency = 0.2 })
	end
	P(Vector3.new(1.1, 0.02, 6), L(5, 0.01, -10, -35), Color3.fromRGB(205, 205, 200), Enum.Material.SmoothPlastic, { CastShadow = false, Transparency = 0.1 })
	P(Vector3.new(2.6, 0.02, 2.6), L(5, 0.01, -10, -35) * CFrame.new(0, 0, 3.2) * CFrame.Angles(0, math.rad(45), 0), Color3.fromRGB(205, 205, 200),
		Enum.Material.SmoothPlastic, { CastShadow = false, Transparency = 0.1 })
	for _, cx in ipairs({ -10, 10 }) do
		P(Vector3.new(5, 0.45, 0.9), L(cx, 0.22, 22.8), Color3.fromRGB(115, 112, 108), Enum.Material.Concrete)
		P(Vector3.new(1.1, 0.47, 0.92), L(cx - 1.6, 0.23, 22.8), Color3.fromRGB(225, 185, 30), Enum.Material.SmoothPlastic)
		P(Vector3.new(1.1, 0.47, 0.92), L(cx + 1.6, 0.23, 22.8), Color3.fromRGB(225, 185, 30), Enum.Material.SmoothPlastic)
	end
	local function cone(cx, back)
		P(Vector3.new(1.5, 0.14, 1.5), L(cx, 0.07, back), Color3.fromRGB(28, 28, 28), Enum.Material.Rubber)
		for k = 0, 5 do
			local rr = 1.0 - k * 0.14
			P(Vector3.new(0.4, rr, rr), L(cx, 0.34 + k * 0.38, back) * CFrame.Angles(0, 0, math.pi / 2),
				(k == 2 or k == 3) and Color3.fromRGB(230, 230, 230) or Color3.fromRGB(250, 90, 20), Enum.Material.SmoothPlastic, { Shape = Enum.PartType.Cylinder })
		end
	end
	cone(-22, 5); cone(-24.5, 8); cone(24, 3)
	for k = 0, 2 do
		P(Vector3.new(1.0, 3.0, 3.0), L(40.5, 0.5 + k, 20.5), Color3.fromRGB(20, 20, 20), Enum.Material.Rubber, { Shape = Enum.PartType.Cylinder })
	end
	for k = 0, 4 do P(Vector3.new(0.85, 0.14, 3.8), L(-37.6 + k * 0.9, 0.55, 19), Color3.fromRGB(115, 86, 52), Enum.Material.WoodPlanks) end
	for _, z in ipairs({ 17.5, 19, 20.5 }) do P(Vector3.new(4.4, 0.45, 0.55), L(-35.8, 0.22, z), Color3.fromRGB(95, 72, 44), Enum.Material.WoodPlanks) end
	P(Vector3.new(2.4, 2.2, 2.4), L(-36.2, 1.72, 19, 12), Color3.fromRGB(130, 98, 56), Enum.Material.WoodPlanks)
	for _, b in ipairs({ { 18, -5 }, { -21, 11 }, { 20, 15 } }) do
		P(Vector3.new(3.6, 2.6, 2.6), L(b[1], 1.8, b[2]) * CFrame.Angles(0, 0, math.pi / 2), Color3.fromRGB(88, 42, 28), Enum.Material.CorrodedMetal, { Shape = Enum.PartType.Cylinder })
	end
	P(Vector3.new(2.1, 1.9, 2.1), L(-31, 0.95, 22), Color3.fromRGB(14, 14, 16), Enum.Material.Plastic, { Shape = Enum.PartType.Ball })
	P(Vector3.new(1.7, 1.5, 1.7), L(-32.7, 0.75, 22.8), Color3.fromRGB(17, 17, 19), Enum.Material.Plastic, { Shape = Enum.PartType.Ball })
	local rngF = Random.new(5)
	for _ = 1, 6 do
		P(Vector3.new(0.7, 0.4, 0.4), L(rngF:NextNumber(-30, 30), 0.2, rngF:NextNumber(-12, 22), rngF:NextNumber(0, 360)),
			Color3.fromRGB(rngF:NextInteger(120, 220), rngF:NextInteger(20, 200), rngF:NextInteger(20, 120)), Enum.Material.Metal, { Shape = Enum.PartType.Cylinder, CastShadow = false })
	end
	for i = 1, 40 do
		local leaf = i > 8
		local cx, back = rngF:NextNumber(-34, 34), rngF:NextNumber(-14, 23)
		if not (math.abs(cx) < 7 and back > -7 and back < 4) then
			P(leaf and Vector3.new(rngF:NextNumber(0.3, 0.5), 0.02, rngF:NextNumber(0.2, 0.32)) or Vector3.new(rngF:NextNumber(0.6, 1), 0.02, rngF:NextNumber(0.5, 0.8)),
				L(cx, 0.015, back, rngF:NextNumber(0, 360)),
				leaf and Color3.fromRGB(rngF:NextInteger(85, 140), rngF:NextInteger(55, 90), rngF:NextInteger(22, 40)) or Color3.fromRGB(190, 186, 176),
				leaf and Enum.Material.Fabric or Enum.Material.SmoothPlastic, { CastShadow = false })
		end
	end
	for _, o in ipairs({ { -10.5, 15, 4 }, { 10.5, 14, 3.4 }, { 15, 2, 2 } }) do
		P(Vector3.new(0.03, o[3], o[3] * 0.75), L(o[1], 0.035, o[2]) * CFrame.Angles(0, 0, math.pi / 2), Color3.fromRGB(22, 21, 26),
			Enum.Material.SmoothPlastic, { Shape = Enum.PartType.Cylinder, Reflectance = 0.2, CastShadow = false })
	end
	P(Vector3.new(0.05, 3, 3), L(-14, 0.025, -8) * CFrame.Angles(0, 0, math.pi / 2), Color3.fromRGB(45, 44, 46), Enum.Material.DiamondPlate,
		{ Shape = Enum.PartType.Cylinder, CastShadow = false })

	-- 6) gedung kota jauh (cadangan kalau latar kota World_City tidak ada)
	local rng = Random.new(7)
	for i = 1, ((world and world:FindFirstChild("World_City", true)) and 0 or 14) do
		local cx = -300 + (i - 1) * 46 + rng:NextNumber(-10, 10)
		local back = rng:NextNumber(260, 430)
		local w, h = rng:NextNumber(26, 50), rng:NextNumber(70, 190)
		local bld = P(Vector3.new(w, h, w), L(cx, h / 2 - 10, back), Color3.fromRGB(16, 16, 24), Enum.Material.SmoothPlastic, { CastShadow = false })
		local g = new("SurfaceGui", { Face = Enum.NormalId.Front, PixelsPerStud = 2, LightInfluence = 0, Brightness = 1.6,
			SizingMode = Enum.SurfaceGuiSizingMode.PixelsPerStud }, bld)
		local cols, rows = math.floor(w / 5), math.floor(h / 6)
		for _ = 1, math.floor(cols * rows * 0.28) do
			new("Frame", { BorderSizePixel = 0, Size = UDim2.fromScale(0.45 / cols, 0.4 / rows),
				Position = UDim2.fromScale((rng:NextInteger(0, cols - 1) + 0.25) / cols, (rng:NextInteger(0, rows - 1) + 0.3) / rows),
				BackgroundColor3 = rng:NextNumber() < 0.8 and Color3.fromRGB(255, 214, 150) or Color3.fromRGB(190, 215, 255) }, g)
		end
		if h > 140 then P(Vector3.new(1.5, 1.5, 1.5), L(cx, h - 9, back), Color3.fromRGB(255, 30, 30), Enum.Material.Neon, { CastShadow = false }) end
	end

	-- 7) mobil: di belakang penari, menghadap kamera dan saling serong ke tengah (seperti foto referensi)
	local carsSrc = findCars()
	local cars = {
		{ prefix = "CarA", cx = -10.5, back = 15, yaw = 26, paint = Color3.fromRGB(96, 6, 14), rim = Color3.fromRGB(24, 24, 27), glow = Color3.fromRGB(255, 25, 50), accent = Color3.fromRGB(240, 170, 30) },
		{ prefix = "CarB", cx = 10.5, back = 15, yaw = -26, paint = Color3.fromRGB(165, 167, 176), rim = Color3.fromRGB(200, 202, 208), glow = Color3.fromRGB(150, 50, 255), accent = Color3.fromRGB(215, 20, 20) },
	}
	for _, c in ipairs(cars) do
		local target = stageFlat * CFrame.new(-c.cx, 0, c.back) * CFrame.Angles(0, math.rad(c.yaw), 0)
		local placed = carsSrc and placeImportedCar(carsSrc, c.prefix, c, target, model)
		if not placed then placed = placeBlockCar(c, target, model, Y) end
		carLights(placed, target, c, model)
	end

	model:SetAttribute("Rain", false)
	model:SetAttribute("NoRipples", true)
	model:SetAttribute("NoReflection", true)
	model:SetAttribute("FloorY", Y)
	model:SetAttribute("Location", "garage")
	model.Parent = workspace

	-- suasana malam habis hujan
	clearLighting()
	pcall(function() Lighting.Technology = Enum.Technology.Future end)
	Lighting.ClockTime = 0.3
	Lighting.Brightness = 0.5
	Lighting.Ambient = Color3.fromRGB(30, 26, 40)
	Lighting.OutdoorAmbient = Color3.fromRGB(44, 38, 60)
	Lighting.EnvironmentDiffuseScale = 0.3
	Lighting.EnvironmentSpecularScale = 1
	Lighting.ExposureCompensation = 0.25
	Lighting.GlobalShadows = true
	Lighting.FogEnd = 100000
	new("Sky", { StarCount = 0, CelestialBodiesShown = false }, Lighting)
	new("Atmosphere", { Density = 0.22, Offset = 0.02, Color = Color3.fromRGB(54, 42, 68), Decay = Color3.fromRGB(24, 16, 36), Glare = 0, Haze = 1.4 }, Lighting)
	new("BloomEffect", { Intensity = 0.55, Size = 24, Threshold = 1.3 }, Lighting)
	new("ColorCorrectionEffect", { Saturation = 0.1, Contrast = 0.14, TintColor = Color3.fromRGB(240, 232, 255) }, Lighting)
	return model
end

---------------------------------------------------------------------
function Locations.apply(key, stageFlat)
	key = key or "ocean"
	if applied then return applied end
	applied = key
	if key == "garage" then
		hideOcean()
		buildGarage(stageFlat)
	end
	return key
end

function Locations.isValid(key)
	for _, l in ipairs(Locations.LIST) do if l.key == key then return true end end
	return false
end

return Locations
