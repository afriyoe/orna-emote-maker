-- ORNA KUY Dance Showcase — SERVER
-- Taruh di ServerScriptService (bersama child: Config, OrnaShowcaseGui).
-- Tugas: ambil item & emote ORNA KUY dari katalog, rakit outfit dengan body
-- terkunci, buat rig per outfit, lalu kirim ke client untuk direkam.

local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local AvatarEditorService = game:GetService("AvatarEditorService")
local MarketplaceService = game:GetService("MarketplaceService")
local InsertService = game:GetService("InsertService")

local Config = require(script:WaitForChild("Config"))
local Locations = require(script:WaitForChild("Locations"))
-- layar HP selalu portrait (video story 9:16), diatur sebelum pemain masuk
if Config.MOBILE_PORTRAIT ~= false then
	pcall(function() game:GetService("StarterGui").ScreenOrientation = Enum.ScreenOrientation.Portrait end)
end
pcall(Locations.init)

-- posisi panggung (sama dengan perhitungan di client)
local function stageFlatCF()
	local sp = workspace:FindFirstChild(Config.STAGE_PART_NAME, true)
	local cf
	if sp and sp:IsA("BasePart") then
		cf = sp.CFrame * CFrame.new(0, sp.Size.Y / 2, 0)
	else
		local hit = workspace:Raycast(Vector3.new(0, 200, 0), Vector3.new(0, -500, 0))
		cf = CFrame.new(0, hit and hit.Position.Y or 0, 0)
	end
	return CFrame.lookAt(cf.Position, cf.Position + Vector3.new(cf.LookVector.X, 0, cf.LookVector.Z))
end
local STAGE_FLAT = stageFlatCF()

Players.CharacterAutoLoads = false -- tidak perlu karakter pemain di video

-- Kunci piano & pohon supaya tidak hanyut/berputar di air (kalau belum diproses builder)
for _, p in ipairs(workspace:GetDescendants()) do
	if p:IsA("BasePart") and (p.Name:find("^Piano_") or p.Name:find("^Sakura_") or p.Name:find("^Refl_")) then
		p.Anchored = true
	end
end

---------------------------------------------------------------------
-- Folder bersama
---------------------------------------------------------------------
local root = ReplicatedStorage:FindFirstChild("OrnaShowcase")
if root then root:Destroy() end
root = Instance.new("Folder")
root.Name = "OrnaShowcase"
root:SetAttribute("Ready", false)
root:SetAttribute("Status", "Menyiapkan...")
root.Parent = ReplicatedStorage

local rigsFolder = Instance.new("Folder")
rigsFolder.Name = "Rigs"
rigsFolder.Parent = root

local emotesFolder = Instance.new("Folder")
emotesFolder.Name = "Emotes"
emotesFolder.Parent = root

local configCopy = script.Config:Clone()
configCopy.Parent = root

local searchRemote = Instance.new("RemoteFunction")
searchRemote.Name = "ClientCatalogSearch"
searchRemote.Parent = root

local function status(msg)
	print("[ORNA] " .. msg)
	root:SetAttribute("Status", msg)
end

---------------------------------------------------------------------
-- Pasang GUI client ke setiap pemain
---------------------------------------------------------------------
local guiTemplate = script:WaitForChild("OrnaShowcaseGui")
local function giveGui(player)
	local pg = player:WaitForChild("PlayerGui")
	if pg:FindFirstChild(guiTemplate.Name) then return end
	local g = guiTemplate:Clone()
	g.ResetOnSpawn = false
	g.Parent = pg
end
Players.PlayerAdded:Connect(giveGui)
for _, p in ipairs(Players:GetPlayers()) do task.spawn(giveGui, p) end

---------------------------------------------------------------------
-- Util tipe aset
---------------------------------------------------------------------
local assetTypeById = {}
for _, item in ipairs(Enum.AssetType:GetEnumItems()) do
	assetTypeById[item.Value] = item.Name
end

local function normType(v)
	if typeof(v) == "EnumItem" then return v.Name end
	if type(v) == "number" then return assetTypeById[v] end
	if type(v) == "string" then return v end
	return nil
end

local productCache = {}
local function productInfo(id)
	if productCache[id] ~= nil then return productCache[id] end
	local ok, info = pcall(MarketplaceService.GetProductInfo, MarketplaceService, id, Enum.InfoType.Asset)
	productCache[id] = ok and info or false
	return productCache[id]
end

local excluded = {}
for _, id in ipairs(Config.EXCLUDE_IDS) do excluded[id] = true end

---------------------------------------------------------------------
-- 1. Ambil katalog ORNA KUY
---------------------------------------------------------------------
local function searchCatalog(creator)
	local params = CatalogSearchParams.new()
	params.SearchKeyword = ""
	pcall(function() params.CreatorName = creator end)
	pcall(function() params.IncludeOffSale = Config.INCLUDE_OFFSALE end)
	pcall(function() params.Limit = 120 end)

	local results = {}
	local pages = AvatarEditorService:SearchCatalog(params)
	while true do
		for _, entry in ipairs(pages:GetCurrentPage()) do
			table.insert(results, entry)
		end
		if pages.IsFinished or #results >= Config.MAX_CATALOG_ITEMS then break end
		pages:AdvanceToNextPageAsync()
	end
	return results
end

local function fetchItems(creator)
	creator = creator or Config.CREATOR_NAME
	status("Mengambil katalog " .. creator .. "...")
	local ok, res = pcall(searchCatalog, creator)
	if not ok then
		warn("[ORNA] Search di server gagal (" .. tostring(res) .. "), coba lewat client...")
		local player = Players:GetPlayers()[1] or Players.PlayerAdded:Wait()
		ok, res = pcall(searchRemote.InvokeClient, searchRemote, player, creator, Config.INCLUDE_OFFSALE, Config.MAX_CATALOG_ITEMS)
	end
	if not ok or type(res) ~= "table" then
		error("[ORNA] Tidak bisa mengambil katalog: " .. tostring(res))
	end

	local items = {}
	for _, e in ipairs(res) do
		local id = e.Id or e.id
		local itemType = e.ItemType or e.itemType
		if id and not excluded[id] and (itemType == nil or itemType == "Asset" or itemType == Enum.AvatarItemType.Asset) then
			local t = normType(e.AssetType or e.assetType)
			local name = e.Name or e.name
			local price = e.Price or e.price
			if not t or not name then
				local info = productInfo(id)
				if info then
					t = t or assetTypeById[info.AssetTypeId]
					name = name or info.Name
					price = price or info.PriceInRobux
				end
			end
			if t then
				table.insert(items, { Id = id, Name = name or ("Item " .. id), Type = t, Price = price })
			end
		end
	end
	status(("Ditemukan %d item %s"):format(#items, creator))
	return items
end

---------------------------------------------------------------------
-- 2. Kelompokkan item ke slot outfit
---------------------------------------------------------------------
-- slot, AccessoryType, layered?, urutan layer (kecil = dekat badan)
local SLOT = {
	Shirt               = { slot = "classicShirt" },
	Pants               = { slot = "classicPants" },
	TShirt              = { slot = "classicTee" },

	TShirtAccessory     = { slot = "top",    acc = "TShirt",     layered = true, order = 5 },
	ShirtAccessory      = { slot = "top",    acc = "Shirt",      layered = true, order = 6 },
	SweaterAccessory    = { slot = "top",    acc = "Sweater",    layered = true, order = 8 },
	JacketAccessory     = { slot = "outer",  acc = "Jacket",     layered = true, order = 10 },
	PantsAccessory      = { slot = "bottom", acc = "Pants",      layered = true, order = 3 },
	ShortsAccessory     = { slot = "bottom", acc = "Shorts",     layered = true, order = 3 },
	DressSkirtAccessory = { slot = "bottom", acc = "DressSkirt", layered = true, order = 4 },
	LeftShoeAccessory   = { slot = "shoeL",  acc = "LeftShoe",   layered = true, order = 1 },
	RightShoeAccessory  = { slot = "shoeR",  acc = "RightShoe",  layered = true, order = 1 },

	HairAccessory       = { slot = "hair",   acc = "Hair" },
	Hat                 = { slot = "extra",  acc = "Hat" },
	FaceAccessory       = { slot = "extra",  acc = "Face" },
	NeckAccessory       = { slot = "extra",  acc = "Neck" },
	ShoulderAccessory   = { slot = "extra",  acc = "Shoulder" },
	FrontAccessory      = { slot = "extra",  acc = "Front" },
	BackAccessory       = { slot = "extra",  acc = "Back" },
	WaistAccessory      = { slot = "extra",  acc = "Waist" },
}

local function groupItems(items)
	local g = { top = {}, outer = {}, bottom = {}, shoeL = {}, shoeR = {}, hair = {}, extra = {},
		classicShirt = {}, classicPants = {}, classicTee = {}, emote = {} }
	for _, it in ipairs(items) do
		if it.Type == "EmoteAnimation" then
			table.insert(g.emote, it)
		else
			local s = SLOT[it.Type]
			if s then
				it.Slot = s
				table.insert(g[s.slot], it)
			end
		end
	end
	-- classic dipakai kalau tidak ada layered
	for _, it in ipairs(g.classicShirt) do table.insert(g.top, it) end
	for _, it in ipairs(g.classicTee) do table.insert(g.top, it) end
	for _, it in ipairs(g.classicPants) do table.insert(g.bottom, it) end
	return g
end

---------------------------------------------------------------------
-- 3. Body dasar (dikunci)
---------------------------------------------------------------------
local function baseDescription()
	local desc
	if Config.BASE_USER_ID and Config.BASE_USER_ID > 0 then
		local ok, d = pcall(Players.GetHumanoidDescriptionFromUserId, Players, Config.BASE_USER_ID)
		if ok then desc = d else warn("[ORNA] Gagal ambil avatar BASE_USER_ID, pakai default") end
	end
	if not desc then
		desc = Instance.new("HumanoidDescription")
		local s = Config.DEFAULT_SCALES
		desc.HeightScale, desc.WidthScale, desc.DepthScale = s.Height, s.Width, s.Depth
		desc.HeadScale, desc.BodyTypeScale, desc.ProportionScale = s.Head, s.BodyType, s.Proportion
	end

	-- buang semua pakaian & aksesori, simpan rambut base (opsional)
	local keepHair = {}
	for _, a in ipairs(desc:GetAccessories(true)) do
		if a.AccessoryType == Enum.AccessoryType.Hair then table.insert(keepHair, a) end
	end
	desc:SetAccessories({}, true)
	desc.Shirt, desc.Pants, desc.GraphicTShirt = 0, 0, 0
	return desc, keepHair
end

local function accSpec(it)
	return {
		AssetId = it.Id,
		AccessoryType = Enum.AccessoryType[it.Slot.acc],
		IsLayered = it.Slot.layered == true,
		Order = it.Slot.layered and it.Slot.order or nil,
	}
end

local CLOTHING_ACC = {
	[Enum.AccessoryType.TShirt] = true, [Enum.AccessoryType.Shirt] = true, [Enum.AccessoryType.Pants] = true,
	[Enum.AccessoryType.Jacket] = true, [Enum.AccessoryType.Sweater] = true, [Enum.AccessoryType.Shorts] = true,
	[Enum.AccessoryType.DressSkirt] = true,
}
local SHOE_ACC = { [Enum.AccessoryType.LeftShoe] = true, [Enum.AccessoryType.RightShoe] = true }

-- Avatar ASLI (body, wajah, kepala, rambut, aksesori), hanya pakaiannya dilepas
local function stripClothes(d, label)
	local keep, hasShoes = {}, false
	for _, acc in ipairs(d:GetAccessories(true)) do
		if SHOE_ACC[acc.AccessoryType] then hasShoes = true end
		if not CLOTHING_ACC[acc.AccessoryType] then table.insert(keep, acc) end
	end
	d.Shirt, d.Pants, d.GraphicTShirt = 0, 0, 0
	return { desc = d, keep = keep, hasShoes = hasShoes, name = label }
end

local function memberDescription(username)
	local okId, userId = pcall(Players.GetUserIdFromNameAsync, Players, username)
	if not okId then warn("[ORNA] Username tidak ditemukan: " .. username) return nil end
	local okD, d = pcall(Players.GetHumanoidDescriptionFromUserId, Players, userId)
	if not okD then warn("[ORNA] Gagal ambil avatar " .. username) return nil end
	return stripClothes(d, username)
end

local function sourceDescription(src)
	local ok, d
	if src.outfit then
		ok, d = pcall(Players.GetHumanoidDescriptionFromOutfitId, Players, src.outfit)
	elseif src.user then
		ok, d = pcall(Players.GetHumanoidDescriptionFromUserId, Players, src.user)
	end
	if not ok or not d then warn("[ORNA] Gagal ambil avatar sumber " .. tostring(src.outfit or src.user)) return nil end
	return stripClothes(d, "")
end

-- Pakaikan outfit ORNA: atasan (inner), outer, celana; sepatu ORNA hanya kalau member tidak punya sepatu
local function buildMemberDescription(w, outfitItems)
	local d = w.desc:Clone()
	local accs = table.clone(w.keep)
	for _, it in ipairs(outfitItems) do
		local slot = it.Slot and it.Slot.slot
		if it.Type == "Shirt" then d.Shirt = it.Id
		elseif it.Type == "Pants" then d.Pants = it.Id
		elseif it.Type == "TShirt" then d.GraphicTShirt = it.Id
		elseif slot == "top" or slot == "outer" or slot == "bottom" then
			table.insert(accs, accSpec(it))
		elseif (slot == "shoeL" or slot == "shoeR") and not w.hasShoes then
			table.insert(accs, accSpec(it))
		end
	end
	d:SetAccessories(accs, true)
	return d
end


local function buildDescription(base, baseHair, outfitItems, forceKeepHair)
	local d = base:Clone()
	local accs, hasHair = {}, false
	for _, it in ipairs(outfitItems) do
		if forceKeepHair and it.Type == "HairAccessory" then continue end
		local t = it.Type
		if t == "Shirt" then d.Shirt = it.Id
		elseif t == "Pants" then d.Pants = it.Id
		elseif t == "TShirt" then d.GraphicTShirt = it.Id
		else
			table.insert(accs, accSpec(it))
			if t == "HairAccessory" then hasHair = true end
		end
	end
	if not hasHair and (forceKeepHair or Config.KEEP_BASE_HAIR_IF_NO_ORNA_HAIR) then
		for _, h in ipairs(baseHair) do table.insert(accs, h) end
	end
	d:SetAccessories(accs, true)
	return d
end

---------------------------------------------------------------------
-- 4. Rakit kombinasi outfit
---------------------------------------------------------------------
local function pick(list, i, stride)
	if #list == 0 then return nil end
	return list[((i - 1) * (stride or 1)) % #list + 1]
end

local function autoOutfits(g)
	local rng = (Config.RANDOM_SEED and Config.RANDOM_SEED ~= 0) and Random.new(Config.RANDOM_SEED) or Random.new()
	local outfits = {}
	local count = Config.MAX_OUTFITS
	local seen = {}
	-- acak urutan item supaya kombinasi beda tiap Play
	for _, list in pairs(g) do
		for i = #list, 2, -1 do
			local j = rng:NextInteger(1, i)
			list[i], list[j] = list[j], list[i]
		end
	end

	for i = 1, count do
		local o = {}
		local top = pick(g.top, i, 1)
		local bottom = pick(g.bottom, i, 3)
		if top then table.insert(o, top) end
		-- dress/skirt panjang tetap boleh dipadu atasan
		if bottom then table.insert(o, bottom) end
		if #g.outer > 0 and rng:NextNumber() < Config.JACKET_CHANCE then
			table.insert(o, pick(g.outer, i, 1))
		end
		local hair = pick(g.hair, i, 1)
		if hair then table.insert(o, hair) end
		local l, r = pick(g.shoeL, i, 1), pick(g.shoeR, i, 1)
		if l then table.insert(o, l) end
		if r then table.insert(o, r) end
		if #g.extra > 0 and rng:NextNumber() < Config.EXTRA_ACCESSORY_CHANCE then
			table.insert(o, g.extra[rng:NextInteger(1, #g.extra)])
		end
		local ids = {}
		for _, it in ipairs(o) do table.insert(ids, it.Id) end
		table.sort(ids)
		local key = table.concat(ids, ",")
		if #o > 0 and not seen[key] then
			seen[key] = true
			table.insert(outfits, o)
		end
	end
	return outfits
end

local function manualOutfits(itemsById)
	local outfits = {}
	for _, ids in ipairs(Config.MANUAL_OUTFITS) do
		local o = {}
		for _, id in ipairs(ids) do
			local it = itemsById[id]
			if not it then
				local info = productInfo(id)
				local t = info and assetTypeById[info.AssetTypeId]
				if t and SLOT[t] then
					it = { Id = id, Name = info.Name, Type = t, Slot = SLOT[t] }
				end
			end
			if it then table.insert(o, it) else warn("[ORNA] Item manual tidak dikenali: " .. id) end
		end
		if #o > 0 then table.insert(outfits, o) end
	end
	return outfits
end

---------------------------------------------------------------------
-- 5. Emote → animasi
---------------------------------------------------------------------
local function animationIdForEmote(emoteId)
	if Config.ANIMATION_FALLBACK[emoteId] then
		return "rbxassetid://" .. Config.ANIMATION_FALLBACK[emoteId]
	end
	local ok, model = pcall(InsertService.LoadAsset, InsertService, emoteId)
	if ok and model then
		local anim = model:FindFirstChildWhichIsA("Animation", true)
		local id = anim and anim.AnimationId
		model:Destroy()
		if id and id ~= "" then return id end
	end
	warn(("[ORNA] Animasi emote %d tidak bisa dibaca otomatis. Isi Config.ANIMATION_FALLBACK[%d]."):format(emoteId, emoteId))
	return nil
end

local function setupEmotes(g)
	local list = {}
	if #Config.EMOTE_IDS > 0 then
		for _, id in ipairs(Config.EMOTE_IDS) do
			local found
			for _, e in ipairs(g.emote) do if e.Id == id then found = e end end
			if not found then
				local info = productInfo(id)
				found = { Id = id, Name = info and info.Name or ("Emote " .. id), Price = info and info.PriceInRobux }
			end
			table.insert(list, found)
		end
	else
		list = g.emote
	end

	local n = 0
	for _, e in ipairs(list) do
		status("Membaca animasi: " .. e.Name)
		local animId = animationIdForEmote(e.Id)
		if animId then
			n += 1
			if e.Price == nil then
				local info = productInfo(e.Id)
				e.Price = info and info.PriceInRobux
			end
			local v = Instance.new("StringValue")
			v.Name = ("Emote%02d"):format(n)
			v.Value = animId
			v:SetAttribute("AssetId", e.Id)
			v:SetAttribute("DisplayName", e.Name)
			v:SetAttribute("Price", e.Price or -1)
			v.Parent = emotesFolder
		end
	end
	return n
end


---------------------------------------------------------------------
-- MODE AKUN: 1 akun acak, body+kepala dikunci, outfit dari saved outfit akun
---------------------------------------------------------------------
local BODY_LOCK = { "Head", "Torso", "LeftArm", "RightArm", "LeftLeg", "RightLeg", "Face",
	"HeightScale", "WidthScale", "DepthScale", "HeadScale", "BodyTypeScale", "ProportionScale",
	"HeadColor", "TorsoColor", "LeftArmColor", "RightArmColor", "LeftLegColor", "RightLegColor" }

local function nameOf(id)
	if not id or id == 0 then return "" end
	local info = productInfo(id)
	return info and string.lower(info.Name or "") or ""
end
local function isCrown(n) return n:find("8%-?%s?bit") ~= nil and n:find("crown") ~= nil end
local function isHeadless(n) return n:find("headless") ~= nil end
local function isKorblox(n) return n:find("korblox") ~= nil end

local function accountSignature(base)
	local sig, has = {}, { headless = false, korblox = false, crown = false }
	if isHeadless(nameOf(base.Head)) then has.headless = true end
	if isKorblox(nameOf(base.RightLeg)) or isKorblox(nameOf(base.LeftLeg)) then has.korblox = true end
	for _, a in ipairs(base:GetAccessories(true)) do
		local n = nameOf(a.AssetId)
		if isCrown(n) or isHeadless(n) or isKorblox(n) then
			table.insert(sig, a)
			if isCrown(n) then has.crown = true end
			if isHeadless(n) then has.headless = true end
			if isKorblox(n) then has.korblox = true end
		end
	end
	return sig, has
end

local function loadAccount(acc, count)
	local ok, base
	if acc.user then ok, base = pcall(Players.GetHumanoidDescriptionFromUserId, Players, acc.user)
	else ok, base = pcall(Players.GetHumanoidDescriptionFromOutfitId, Players, acc.outfit) end
	if not (ok and base) then return nil end
	local sig, has = accountSignature(base)
	if not (has.headless and has.korblox and has.crown) then return nil end
	local descs = { base }
	if count <= 1 then return descs end
	local rr = Random.new()
	local ids = table.clone(acc.outfits or {})
	for i = #ids, 2, -1 do local j = rr:NextInteger(1, i); ids[i], ids[j] = ids[j], ids[i] end
	for _, oid in ipairs(ids) do
		if #descs >= count then break end
		local okO, d = pcall(Players.GetHumanoidDescriptionFromOutfitId, Players, oid)
		if okO and d then
			for _, prop in ipairs(BODY_LOCK) do d[prop] = base[prop] end
			local accs, seen = {}, {}
			for _, a in ipairs(sig) do table.insert(accs, a); seen[a.AssetId] = true end
			for _, a in ipairs(d:GetAccessories(true)) do
				if not seen[a.AssetId] then
					local n = nameOf(a.AssetId)
					if not (isCrown(n) or isHeadless(n) or isKorblox(n)) then
						table.insert(accs, a); seen[a.AssetId] = true
					end
				end
			end
			d:SetAccessories(accs, true)
			table.insert(descs, d)
		end
	end
	return descs
end

local function defaultDescription(kind)
	local d = Instance.new("HumanoidDescription")
	local skin = Config.DEFAULT_SKIN or Color3.fromRGB(241, 216, 202)
	d.HeadColor, d.TorsoColor = skin, skin
	d.LeftArmColor, d.RightArmColor, d.LeftLegColor, d.RightLegColor = skin, skin, skin, skin
	if kind == "blocky" then -- blocky botak, kaos & celana pendek hitam
		local a = {}
		if (Config.BLOCKY_TEE or 0) > 0 then
			table.insert(a, { AssetId = Config.BLOCKY_TEE, AccessoryType = Enum.AccessoryType.TShirt, IsLayered = true, Order = 5 })
		end
		if (Config.BLOCKY_SHORTS or 0) > 0 then
			table.insert(a, { AssetId = Config.BLOCKY_SHORTS, AccessoryType = Enum.AccessoryType.Shorts, IsLayered = true, Order = 3 })
		end
		d:SetAccessories(a, true)
		return d
	end

	d.Head = Config.HEADLESS_HEAD or 0
	d.RightLeg = Config.KORBLOX_RIGHT_LEG or 0
	local accs = {}
	if (Config.CROWN_ACCESSORY or 0) > 0 then
		table.insert(accs, { AssetId = Config.CROWN_ACCESSORY, AccessoryType = Enum.AccessoryType.Hat, IsLayered = false })
	end
	if kind == "headless_f" then
		d.Torso = Config.FEMALE_TORSO or 0
		d.RightArm = Config.FEMALE_RIGHT_ARM or 0
		d.LeftArm = Config.FEMALE_LEFT_ARM or 0
		d.WidthScale, d.DepthScale, d.BodyTypeScale, d.ProportionScale = 0.8, 0.85, 0, 0.3
		if (Config.FEMALE_HAIR or 0) > 0 then
			table.insert(accs, { AssetId = Config.FEMALE_HAIR, AccessoryType = Enum.AccessoryType.Hair, IsLayered = false })
		end
		if (Config.FEMALE_DRESS or 0) > 0 then
			table.insert(accs, { AssetId = Config.FEMALE_DRESS, AccessoryType = Enum.AccessoryType.DressSkirt, IsLayered = true, Order = 4 })
		end
	else -- headless cowok
		d.Shirt = Config.MALE_SHIRT or 0
		d.Pants = Config.MALE_PANTS or 0
		if (Config.MALE_HAIR or 0) > 0 then
			table.insert(accs, { AssetId = Config.MALE_HAIR, AccessoryType = Enum.AccessoryType.Hair, IsLayered = false })
		end
	end
	d:SetAccessories(accs, true)
	return d
end
local function blockyDescription() return defaultDescription("blocky") end

local dancersFolder = Instance.new("Folder")
dancersFolder.Name = "Dancers"
dancersFolder.Parent = root

local buildRemote = Instance.new("RemoteFunction")
buildRemote.Name = "BuildDancers"
buildRemote.Parent = root

local function makeRig(desc, name, parent)
	local okRig, rig = pcall(Players.CreateHumanoidModelFromDescription, Players, desc, Enum.HumanoidRigType.R15)
	if okRig and rig then
		rig.Name = name
		local hum = rig:FindFirstChildOfClass("Humanoid")
		if hum then hum.DisplayDistanceType = Enum.HumanoidDisplayDistanceType.None end
		rig.Parent = parent
		return true
	end
	warn("[ORNA] Gagal membuat rig: " .. tostring(rig))
	return false
end

-- specs = { {gender="any"|"f"|"m", account="random"|"blocky"|userId}, ... }
buildRemote.OnServerInvoke = function(player, specs, changeOutfits, location)
	if type(location) == "string" and Locations.isValid(location) then
		local ok, err = pcall(Locations.apply, location, STAGE_FLAT)
		if not ok then warn("[ORNA] Gagal memuat lokasi " .. location .. ": " .. tostring(err)) end
	end
	dancersFolder:ClearAllChildren()
	local n = #specs
	local perDancer = 1
	if changeOutfits then
		perDancer = math.clamp(math.floor(Config.OUTFITS_PER_PLAY / math.max(1, n * 0.6)), 4, Config.OUTFITS_PER_PLAY)
	end
	local used = {}
	for _, sp in ipairs(specs) do if type(sp.account) == "number" then used[sp.account] = true end end

	for i, sp in ipairs(specs) do
		local folder = Instance.new("Folder")
		folder.Name = "D" .. i
		local descs
		if sp.account == "blocky" then
			descs = { defaultDescription("blocky") }
		elseif sp.account == "headless" or sp.account == "headless_m" then
			descs = { defaultDescription("headless_m") }
		elseif sp.account == "headless_f" then
			descs = { defaultDescription("headless_f") }
		elseif type(sp.account) == "table" and sp.account.username then
			status(("Memuat avatar @%s..."):format(sp.account.username))
			local okId, uid = pcall(Players.GetUserIdFromNameAsync, Players, sp.account.username)
			if okId and uid then
				local okD, d = pcall(Players.GetHumanoidDescriptionFromUserId, Players, uid)
				if okD and d then
					descs = { d }
					print(("[ORNA] Penari %d: @%s (manual)"):format(i, sp.account.username))
				end
			end
			if not descs then warn("[ORNA] Username tidak ditemukan: " .. sp.account.username) end
		end
		if not descs and sp.account ~= "blocky" and sp.account ~= "headless" and sp.account ~= "headless_m" and sp.account ~= "headless_f" then
			local candidates = {}
			if type(sp.account) == "number" then
				for _, acc in ipairs(Config.ACCOUNT_POOL) do if acc.user == sp.account then table.insert(candidates, acc) end end
			end
			local rr = Random.new()
			local rest = {}
			for _, acc in ipairs(Config.ACCOUNT_POOL) do
				if not used[acc.user] and (sp.gender == "any" or sp.gender == nil or acc.gender == sp.gender) then
					table.insert(rest, acc)
				end
			end
			for k = #rest, 2, -1 do local j = rr:NextInteger(1, k); rest[k], rest[j] = rest[j], rest[k] end
			for _, acc in ipairs(rest) do table.insert(candidates, acc) end
			for _, acc in ipairs(candidates) do
				status(("Memuat avatar penari %d/%d..."):format(i, n))
				descs = loadAccount(acc, perDancer)
				if descs then
					used[acc.user] = true
					local num = 0
					for k, a2 in ipairs(Config.ACCOUNT_POOL) do if a2 == acc then num = k end end
					print(("[ORNA] Penari %d: Avatar %d (%s)"):format(i, num, acc.gender == "f" and "cewek" or "cowok"))
					break
				end
			end
			descs = descs or { blockyDescription() }
		end
		for k, d in ipairs(descs) do
			status(("Merakit penari %d/%d — outfit %d/%d"):format(i, n, k, #descs))
			makeRig(d, ("Outfit%02d"):format(k), folder)
		end
		folder.Parent = dancersFolder
	end
	status("Siap")
	return #dancersFolder:GetChildren()
end


---------------------------------------------------------------------
-- MODE OTOMATIS: ambil job dari dashboard
---------------------------------------------------------------------
local HttpService = game:GetService("HttpService")
local function fetchJob()
	local J = Config.JOB
	if not (J and J.ENABLED) then return nil end
	local url = ("https://api.github.com/repos/%s/contents/%s?ref=%s"):format(J.REPO, J.PATH, J.BRANCH or "main")
	local headers = { Accept = "application/vnd.github.raw", ["X-GitHub-Api-Version"] = "2022-11-28" }
	if J.TOKEN and J.TOKEN ~= "" then headers.Authorization = "Bearer " .. J.TOKEN end
	local ok, res = pcall(HttpService.RequestAsync, HttpService, { Url = url, Method = "GET", Headers = headers })
	if not ok or not res.Success then
		warn("[ORNA] Gagal membaca job dashboard: " .. tostring(ok and res.StatusCode or res))
		return nil
	end
	local okJ, job = pcall(HttpService.JSONDecode, HttpService, res.Body)
	if not okJ or type(job) ~= "table" then warn("[ORNA] Job dashboard tidak valid") return nil end
	print("[ORNA] Mode otomatis: job " .. tostring(job.id))
	return job
end
-- job dari launchData deeplink (dikirim perekam otomatis), format ringkas:
-- v1;d=15;f=111;b=60;p=100;D=d2,1,any,hm|c123,2,f,a5|d1,3,m,uNama
local LAUNCH_ACC = { r = "random", b = "blocky", hm = "headless_m", hf = "headless_f" }
local function decodeLaunch(s)
	if type(s) ~= "string" or s:sub(1, 3) ~= "v1;" then return nil end
	local job = { dancers = {} }
	for k, v in s:sub(4):gmatch("(%a)=([^;]*)") do
		if k == "d" then job.duration = tonumber(v)
		elseif k == "i" then job.id = v
		elseif k == "f" then
			job.change = v:sub(1, 1) == "1"; job.brand = v:sub(2, 2) == "1"; job.products = v:sub(3, 3) == "1"
		elseif k == "b" then job.brandPct = tonumber(v)
		elseif k == "p" then job.productPct = tonumber(v)
		elseif k == "s" then job.switchMode = tonumber(v)
		elseif k == "l" then job.location = v
		elseif k == "D" then
			for part in v:gmatch("[^|]+") do
				local e, pos, g, a = part:match("^([^,]*),([^,]*),([^,]*),(.*)$")
				if e then
					local emote = e:sub(1, 1) == "c" and { type = "catalog", id = tonumber(e:sub(2)) }
						or { type = "default", index = tonumber(e:sub(2)) or 1 }
					local acc = LAUNCH_ACC[a]
					if not acc and a:sub(1, 1) == "a" and tonumber(a:sub(2)) then acc = { avatar = tonumber(a:sub(2)) }
					elseif not acc and a:sub(1, 1) == "u" and #a > 1 then acc = { username = a:sub(2) } end
					table.insert(job.dancers, { emote = emote, pos = tonumber(pos) or 2,
						gender = (g == "f" or g == "m") and g or "any", account = acc or "random" })
				end
			end
		end
	end
	return #job.dancers > 0 and job or nil
end

local function useJob(job)
	root:SetAttribute("JobJson", HttpService:JSONEncode(job))
	-- emote katalog dari job ikut dimuat
	for _, d in ipairs(job.dancers or {}) do
		if type(d.emote) == "table" and d.emote.type == "catalog" and tonumber(d.emote.id) then
			table.insert(Config.EMOTE_IDS, tonumber(d.emote.id))
		end
	end
end

local currentJob = fetchJob()
if currentJob then useJob(currentJob) end

local function checkLaunch(player)
	local okJ, jd = pcall(function() return player:GetJoinData() end)
	local ld = okJ and type(jd) == "table" and jd.LaunchData or nil
	if type(ld) == "string" and ld ~= "" then
		local job = decodeLaunch(ld)
		if not job and ld:sub(1, 2) == "j=" and Config.JOB and Config.JOB.REPO then
			-- job terlalu panjang untuk launchData: ambil file job lewat GitHub
			local saved = Config.JOB.PATH
			Config.JOB.PATH = "video/jobs/" .. ld:sub(3):gsub("[^%w_-]", "") .. ".json"
			local wasOn = Config.JOB.ENABLED
			Config.JOB.ENABLED = true
			job = fetchJob()
			Config.JOB.PATH, Config.JOB.ENABLED = saved, wasOn
		end
		if job then
			print("[ORNA] Mode otomatis dari launchData, penari: " .. #(job.dancers or {}))
			useJob(job)
		else
			warn("[ORNA] launchData tidak dikenali: " .. ld:sub(1, 60))
		end
	end
	root:SetAttribute("JobChecked", true)
end
Players.PlayerAdded:Connect(checkLaunch)
for _, p in ipairs(Players:GetPlayers()) do task.spawn(checkLaunch, p) end

---------------------------------------------------------------------
-- MAIN
---------------------------------------------------------------------
local ok, err = pcall(function()
	local items, g = {}, nil
	if not (Config.ACCOUNT_MODE and Config.ACCOUNT_POOL and #Config.ACCOUNT_POOL > 0) then
		items = fetchItems(Config.CREATOR_NAME)
	end
	local itemsById = {}
	for _, it in ipairs(items) do itemsById[it.Id] = it end
	g = groupItems(items)

	-- emote dari toko emote (ORNA EMOTE)
	local emoteItems = {}
	if Config.EMOTE_CREATOR_NAME and Config.EMOTE_CREATOR_NAME ~= "" then
		local okE, res = pcall(fetchItems, Config.EMOTE_CREATOR_NAME)
		if okE then emoteItems = res else warn("[ORNA] Toko emote belum bisa dibaca: " .. tostring(res)) end
	end
	local ge = groupItems(emoteItems)
	for _, e in ipairs(g.emote) do table.insert(ge.emote, e) end

	local emoteCount = setupEmotes(ge)
	if Config.USE_DEFAULT_DANCES_IF_EMPTY and (emoteCount == 0 or Config.ALWAYS_SHOW_DEFAULT_DANCES) then
		for _, d in ipairs(Config.DEFAULT_DANCES) do
			emoteCount += 1
			local v = Instance.new("StringValue")
			v.Name = ("Emote%02d"):format(emoteCount)
			v.Value = "rbxassetid://" .. d.AnimationId
			v:SetAttribute("AssetId", 0)
			v:SetAttribute("DisplayName", d.Name)
			v:SetAttribute("Price", -1)
			v.Parent = emotesFolder
		end
	end
	if emoteCount == 0 then
		error("Tidak ada emote yang bisa diputar. Isi Config.EMOTE_IDS dan/atau Config.ANIMATION_FALLBACK.")
	end

	if Config.ACCOUNT_MODE and Config.ACCOUNT_POOL and #Config.ACCOUNT_POOL > 0 then
		root:SetAttribute("AccountMode", true)
	else
		local outfits = (#Config.MANUAL_OUTFITS > 0) and manualOutfits(itemsById) or autoOutfits(g)
		if #outfits == 0 then error("Tidak ada item pakaian " .. Config.CREATOR_NAME .. " yang ditemukan.") end

		local base, baseHair = baseDescription()

		-- daftar "pemakai": member ORNA (kalau diisi), kalau tidak pakai body dasar
		local wearers = {}
		local sources = {}
		if Config.AVATAR_SOURCES and #Config.AVATAR_SOURCES > 0 then
			sources = Config.AVATAR_SOURCES
		elseif Config.AVATAR_POOL and #Config.AVATAR_POOL > 0 then
			sources = table.clone(Config.AVATAR_POOL)
			local rr = Random.new()
			for i = #sources, 2, -1 do
				local j = rr:NextInteger(1, i)
				sources[i], sources[j] = sources[j], sources[i]
			end
		end
		if #sources > 0 then
			local want = (Config.AVATAR_SOURCES and #Config.AVATAR_SOURCES > 0) and #sources or Config.AVATARS_PER_PLAY
			for _, src in ipairs(sources) do
				if #wearers >= want then break end
				status(("Mengambil avatar %d/%d..."):format(#wearers + 1, want))
				local w = sourceDescription(src)
				if w then table.insert(wearers, w) end
			end
		else
			for _, name in ipairs(Config.MEMBER_USERNAMES) do
				status("Mengambil avatar @" .. name .. "...")
				local w = memberDescription(name)
				if w then table.insert(wearers, w) end
			end
		end
		local total = #outfits
		if #wearers > 0 then total = math.max(#wearers, 1) end

		for i = 1, total do
			local items_ = outfits[(i - 1) % #outfits + 1]
			local w = wearers[i]
			status(("Merakit outfit %d/%d..."):format(i, total))
			local desc
			if w then
				desc = buildMemberDescription(w, items_)
			else
				desc = buildDescription(base, baseHair, items_)
			end
			local okRig, rig = pcall(Players.CreateHumanoidModelFromDescription, Players, desc, Enum.HumanoidRigType.R15)
			if okRig and rig then
				rig.Name = ("Outfit%02d"):format(i)
				local names = {}
				for _, it in ipairs(items_) do
					local sl = it.Slot and it.Slot.slot
					if not w or sl == "top" or sl == "outer" or sl == "bottom"
						or sl == "classicShirt" or sl == "classicPants" or sl == "classicTee" then
						table.insert(names, it.Name)
					end
				end
				rig:SetAttribute("ItemNames", table.concat(names, "  •  "))
				rig:SetAttribute("Username", w and w.name or "")
				local hum = rig:FindFirstChildOfClass("Humanoid")
				if hum then hum.DisplayDistanceType = Enum.HumanoidDisplayDistanceType.None end
				rig.Parent = rigsFolder
			else
				warn("[ORNA] Gagal membuat rig outfit " .. i .. ": " .. tostring(rig))
			end
		end
	end

	if not root:GetAttribute("AccountMode") and #rigsFolder:GetChildren() == 0 then error("Semua rig gagal dibuat.") end
	status(("Siap: %d outfit, %d dance"):format(#rigsFolder:GetChildren(), emoteCount))
	root:SetAttribute("Ready", true)
end)

if not ok then
	status("ERROR: " .. tostring(err))
	warn("[ORNA] " .. tostring(err))
end
