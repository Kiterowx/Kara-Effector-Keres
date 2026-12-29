script_name = "Kara Effector Keres"
script_description = "KE-K · Generar, editar y guardar efectos de karaoke"
script_author = "Kiterow"
script_version = "0.2.0"

local modes = {"LIfx", "HLfx", "LOfx", "SHfx", "TLfx", "FTfx"}
local phases = {"Intro", "Activa", "Cierre", "Shape", "Traducción", "Función"}
local keys = {"intro", "active", "outro", "shape", "translation", "function"}
local flows = {"Intro + Activa + Cierre", "Intro + Activa + Cierre + Shape", "Todas las categorías", "Personalizado",
    "Keres · Aurora", "Keres · Pulso", "Keres · Tinta"}
local templates = {"Line", "Word", "Syl", "Syl Multi", "Furi", "Char", "Convert to Hiragana",
    "Convert to Katakana", "Convert to Romaji", "Translation Line", "Translation Word", "Translation Char",
    "Template Line [Word]", "Template Line [Syl]", "Template Line [Char]"}
local filters = {"XY-VSFilter", "No Tags Color and Alpha"}
local languages = {"Lua", "Automation Auto-4"}
local boolField = {[4]=true, [5]=true, [33]=true, [34]=true}
local defaultName = "ABC Create New fx"
local selected, all = "Líneas seleccionadas", "Todas las líneas"
local sep = package and package.config and package.config:sub(1, 1) or "/"
local cache
local limit = 16777216
local cancel = {}

local function check(ok, why)
    if not ok then error(why, 0) end
    return ok
end

local function copy(t)
    local out = {}
    for k,v in pairs(t) do out[k] = type(v) == "table" and copy(v) or v end
    return out
end

local function find(list, value)
    for i, v in ipairs(list) do if v == value then return i end end
end

local function progress(task, pct)
    if aegisub.progress then
        if aegisub.progress.is_cancelled() then error(cancel, 0) end
        if task then aegisub.progress.task(task) end
        if pct then aegisub.progress.set(pct) end
    end
end

local function dialog(ui, buttons, ok)
    return aegisub.dialog.display(ui, buttons, {ok=ok or buttons[1], cancel=buttons[#buttons]})
end

local function excerpt(text, n)
    if #text <= n then return text end
    local tail=text:sub(n+1,n+1):match("[\128-\191]")
    local head=text:sub(1,n)
    if tail then head=head:gsub("[\194-\244][\128-\191]*$", "") end
    return head.."…"
end

local function notice(message, action, title, omissions)
    local text = tostring(message):gsub("[\r\n]+$", "")
    local _, lines = text:gsub("\n", "")
    local panel = {{class="label", label=text, x=0, y=0, width=8, height=lines+1}}
    local long = false
    for line in text:gmatch("[^\n]+") do if #line>94 then long=true break end end
    if title or lines>12 or long then
        panel = {
            {class="label",label=title or "Kara Effector Keres · Puedes seleccionar y copiar los detalles del mensaje.",x=0,y=0,width=46,height=1},
            {class="textbox",text=excerpt(text,24576),name="details",x=0,y=1,width=46,height=14},
        }
    end
    if action then
        local back=title and "Cerrar" or "Volver"
        local buttons=omissions and {action,"Ver omisiones",back} or {action,back}
        while true do
            local choice=dialog(panel,buttons,back)
            if choice~="Ver omisiones" then return choice==action end
            notice(omissions,nil,"Kara Effector Keres · Omisiones")
        end
    end
    dialog(panel, {"Cerrar"})
end

local function attempt(fn, ...)
    local ok, a, b = pcall(fn, ...)
    if ok then return a,b end
    if a == cancel then error(cancel, 0) end
    notice(a)
    return nil,tostring(a)
end

local function encode(s)
    return (tostring(s):gsub("%%","%%25"):gsub("\t","%%09"):gsub("\n","%%0A"):gsub("\r","%%0D"))
end

local function decode(s)
    return (s:gsub("%%(%x%x)", function(n) return string.char(tonumber(n,16)) end))
end

local function record(fields)
    local t = {}
    for i, s in ipairs(fields) do t[i] = encode(s) end
    return table.concat(t, "\t")
end

local function split(s)
    local fields, pos = {}, 1
    while true do
        local n = s:find("\t",pos,true)
        fields[#fields+1] = decode(s:sub(pos,n and n-1 or -1))
        if not n then return fields end
        pos = n+1
    end
end

local function adler(s)
    local a,b = 1,0
    for i=1,#s do
        a = (a+s:byte(i)) % 65521
        b = (b+a) % 65521
    end
    return b*65536+a
end

local function join(root, part)
    return root:gsub("[/\\]+$", "") .. sep .. part:gsub("/", sep)
end

local function exists(path)
    local f = io.open(path, "rb")
    if f then f:close() return true end
    return false
end

local shortPaths={}
local function windowsFolder(root)
    if sep~="\\" or not root:find("[\128-\255%%!]") or not io.popen then return root end
    if shortPaths[root] then return shortPaths[root] end
    local drive=root:match("^(%a:)[/\\]")
    if not drive then return root end
    local parent=drive
    local function wide(s)
        local bytes={}
        local function unit(n) bytes[#bytes+1]=string.char(n%256,math.floor(n/256)) end
        for c in s:gmatch("[\1-\127\194-\244][\128-\191]*") do
            local cp=c:byte()
            if #c>1 then
                cp=cp%2^(7-#c)
                for j=2,#c do cp=cp*64+c:byte(j)%64 end
            end
            if cp>65535 then
                cp=cp-65536
                unit(55296+math.floor(cp/1024))
                cp=56320+cp%1024
            end
            unit(cp)
        end
        return table.concat(bytes)
    end
    for part in root:sub(4):gmatch("[^/\\]+") do
        local item=part
        if item:find("[\128-\255%%!]") then
            if parent:find('["%%!%c]') then return root end
            local ok,pipe=pcall(io.popen,'cmd.exe /d /v:off /u /c dir /x /a:d "'..parent..'\\*"','rb')
            if not ok or not pipe then return root end
            local data=pipe:read(2097152) or ""
            pipe:close()
            local start,short=1
            local tail=wide(item)
            while start<=#data do
                local stop=data:find("\r\0\n\0",start,true)
                if not stop then break end
                if stop-start>#tail and data:sub(stop-#tail,stop-1)==tail then
                    local lead=data:sub(start,stop-#tail-1):gsub("%z","")
                    short=lead:match("<[^>]+>%s+([%w_~%.%-]+)%s+$")
                    if short and short:find("~",1,true) then break end
                    short=nil
                end
                start=stop+4
            end
            if not short then return root end
            item=short
        end
        parent=parent.."\\"..item
    end
    shortPaths[root]=parent
    return parent
end

local function paths()
    local user = aegisub.decode_path("?user")
    if user:match("^%a:[/\\]") or user:match("^\\\\") then sep = "\\" end
    user=windowsFolder(user)
    local options = {}
    if debug and debug.getinfo then
        local path = debug.getinfo(1, "S").source:match("^@(.+)[/\\]autoload[/\\][^/\\]+$")
        if path and path:match("^[/\\]") or path and path:match("^%a:[/\\]") then
            options[#options+1] = path
        end
    end
    options[#options+1] = join(user,"automation")
    options[#options+1] = join(aegisub.decode_path("?data"),"automation")
    for _, root in ipairs(options) do
        local root=windowsFolder(root)
        local engine = join(root, "include/kite/ke-k") .. (sep == "\\" and ".exe" or "")
        local lib = join(root, "include/kite/effects.kfx")
        if exists(engine) and exists(lib) then
            return {exe=engine, lib=lib, user=user, db=join(user,"Kara-Effector-Keres.kfx")}
        end
    end
    error("Falta el motor o la biblioteca en automation/include/kite.\nExtrae los tres archivos del paquete para tu sistema.", 0)
end

local function read(path, max)
    local f, why, code = io.open(path, "rb")
    if not f then return nil, why, code end
    local data, err = f:read((max or limit)+1)
    f:close()
    check(not err, err)
    data = data or ""
    check(#data <= (max or limit), "Archivo demasiado grande\n"..path)
    return data
end

local serial = 0
local function nonce()
    serial = serial+1
    local salt=adler(tostring({})..tostring(os.clock())..tostring(serial))
    return ("%x-%08x"):format(os.time(),salt)
end

local function write(path, data)
    local f, err = io.open(path, "wb")
    check(f, err)
    local ok, why = f:write(data)
    local closed, message = f:close()
    check(ok and closed, why or message or "Error de escritura")
end

local function valid(f)
    check(#f==35,"Se esperaban 35 campos por efecto.")
    check(f[2]:match("%S") and not f[2]:find("%c") and #f[2]<=512,
        "Elige un nombre de hasta 512 bytes sin tabulaciones ni saltos de línea.")
    local name=f[2].." · "
    check(find(modes,f[1]),name.."Categoría desconocida.")
    check(find(templates,f[3]),name.."Plantilla desconocida.")
    check(find(languages,f[32]),name.."Elige Lua o Automation Auto-4 en Lenguaje.")
    check(f[35]=="" or find({"Line","Word","Syl","Char"},f[35]),
        name.."En Conservar etiquetas elige Line, Word, Syl o Char, o deja el campo vacío.")
    for i,s in ipairs(f) do
        check(#s<=262144 and not s:find("%z"),name.."El campo "..i.." supera 256 KiB o contiene un carácter nulo.")
        if boolField[i] then check(s=="0" or s=="1",name.."El campo "..i.." debe ser 0 o 1.") end
    end
    for j,c in ipairs({1,3,4}) do
        local a=tonumber(f[j+8])
        check(f[j+5]:match("^#%x%x%x%x%x%x$"),name.."Usa un color hexadecimal #RRGGBB en el canal "..c..".")
        check(f[j+8]:match("^%d+$") and a and a<=255,name.."Usa un alfa entero entre 0 y 255 en el canal "..c..".")
    end
    return f
end

local function loadIndex(path)
    local file, err = io.open(path, "rb")
    check(file, err)
    local header = (file:read(128) or ""):match("^([^\n]*)\n") or ""
    file:seek("set",#header+1)
    local start = file:seek()
    local size = file:seek("end")
    if cache and cache.path == path and cache.header == header and cache.size == size then
        file:close()
        return cache
    end
    cache=nil
    local sum,count,n,bytes,legal,hash,history,checksum=header:match(
        "^KFX3\t(%d+)\t(%d+)\t(%d+)\t(%d+)\t(%d+)\t(%d+)\t(%d+)\t(%d+)$")
    if not sum then
        sum,count,n,bytes,legal,hash=header:match("^KFX2\t(%d+)\t(%d+)\t(%d+)\t(%d+)\t(%d+)\t(%d+)$")
    end
    history=tonumber(history) or 0
    if not sum then
        sum,count,n,bytes=header:match("^KFX1\t(%d+)\t(%d+)\t(%d+)\t(%d+)$")
    end
    n,bytes,count,legal=tonumber(n),tonumber(bytes),tonumber(count),tonumber(legal) or 0
    local msg = "Índice de efectos dañado. Vuelve a extraer effects.kfx."
    local index
    if n and n > 0 and n <= limit and count > 0 and count <= 100000 and legal<=limit
        and history<=limit and bytes+start+n+legal+history==size and file:seek("set",start) then index=file:read(n) end
    file:close()
    check(index and adler(index) == tonumber(sum), msg)
    local out = {path=path,header=header,size=size,entries={},count=count,data={},modes={},lists={},ring={},slot=1}
    out.noticeSize,out.noticeHash=legal,tonumber(hash)
    out.aliasSize,out.aliasHash=history,tonumber(checksum)
    local offset, variants = 0, {}
    for row in index:gmatch("[^\n]+") do
        local mode, name, pos, len, hash = row:match("^(%w+)\t([^\t]+)\t(%d+)\t(%d+)\t(%d+)$")
        pos, len = tonumber(pos), tonumber(len)
        check(pos == offset and len > 0 and len <= 2097152 and find(modes,mode), msg)
        name = decode(name)
        local key=mode.."\t"..name
        local variant=(variants[key] or 0)+1
        variants[key]=variant
        local entry={mode=mode,name=name,variant=variant,offset=start+n+pos,size=len,hash=tonumber(hash)}
        out.entries[#out.entries+1]=entry
        local group=out.modes[mode] or {}
        group[#group+1]=entry
        out.modes[mode]=group
        offset = offset+len
    end
    check(offset == bytes and #out.entries == count, msg)
    for _,m in ipairs(modes) do check(variants[m.."\t"..defaultName],msg) end
    cache = out
    return out
end

local function definition(entry, stream)
    if entry.fields then return copy(entry.fields) end
    local fields = cache.data[entry.offset]
    if not fields then
        local f = stream or check(io.open(cache.path,"rb"))
        local data = f:seek("set",entry.offset) and f:read(entry.size)
        if not stream then f:close() end
        check(data and #data == entry.size and adler(data) == entry.hash,
            "El efecto cambió o está dañado. Vuelve a abrir el macro.\n"..entry.name)
        fields = valid(split(data))
        check(fields[1] == entry.mode and fields[2] == entry.name, "El índice no corresponde al efecto.")
        if stream then return fields end
        local oldest=cache.ring[cache.slot]
        if oldest then cache.data[oldest]=nil end
        cache.ring[cache.slot]=entry.offset
        cache.slot=cache.slot%64+1
        cache.data[entry.offset]=fields
    end
    return copy(fields)
end

local function previousFormulas()
    if cache.aliases then return cache.aliases end
    local file=check(io.open(cache.path,"rb"))
    local n=cache.aliasSize
    local source=file:seek("set",cache.size-cache.noticeSize-n) and file:read(n)
    file:close()
    local msg="No se pudo comprobar el índice de versiones anteriores. Vuelve a extraer effects.kfx."
    check(source and #source==n and adler(source)==cache.aliasHash,msg)
    local aliases={defaults={}}
    for row in source:gmatch("[^\n]+") do
        local key,i,defaults=row:match("^([*+]?%d+%-%d+%-%d+)\t(%d+)(.*)$")
        local entry=cache.entries[tonumber(i)]
        check(entry and not aliases[key],msg)
        aliases[key]=entry
        if defaults~="" then
            check(key:sub(1,1)=="*" and defaults:sub(1,1)=="\t",msg)
            aliases.defaults[key]=defaults
        end
    end
    cache.aliases=aliases
    return aliases
end

local function signature(f,variables)
    local data=table.concat({f[1],f[3],table.concat(f,"\0",12,30),variables,f[32]},"\0")
    local value=0
    for i=1,#data do value=(value*65599+data:byte(i))%4294967296 end
    return ("%d-%.0f-%.0f"):format(#data,adler(data),value)
end

local function transfer(source,values,mask)
    local result=(source.."\n"):gsub("([^\n]*)\n",function(line)
        local name,eq,value,tail=line:match("^([A-Za-z_][A-Za-z_0-9]*)([ \t]*=[ \t]*)([^ \t;]+)([ \t]*;?[ \t]*)$")
        if name then
            local boolean=value=="true" or value=="false"
            local unit=value:match("mid[12]$") or value:match("l[io][sw]?$") or value:match("[rf]$") or ""
            local number=value:sub(1,#value-#unit)
            if boolean or number:match("^%-?[%d%.][%d%.%+%-eE]*$") and tonumber(number) then
                if mask then
                    values[name]={value,boolean,unit}
                    return name..eq.."?"..(boolean and "bool" or unit)..tail.."\n"
                end
                local v=values[name]
                if v and v[2]==boolean and v[3]==unit then
                    values[name]=nil
                    return name..eq..v[1]..tail.."\n"
                end
            end
        end
        return line.."\n"
    end)
    return result:sub(1,-2)
end

local function restoreFormula(source)
    local f=copy(source)
    if not cache or cache.aliasSize==0 then return f end
    local aliases=previousFormulas()
    local exact=signature(f,f[31])
    local entry=aliases[exact]
    if not entry then
        local named=aliases["+"..exact]
        if named and named.name==f[2] then entry=named end
    end
    local values={}
    if not entry then
        local masked=transfer(f[31],values,true)
        if not next(values) then return f end
        local key="*"..signature(f,masked)
        entry=aliases[key]
        local defaults=aliases.defaults[key]
        if defaults then
            for old,name in defaults:gmatch("([%w_]+)>([%w_]+)") do
                if values[name] then return f end
                values[name],values[old]=values[old],nil
            end
            for name,old in defaults:gmatch("([%w_]+)=(%S+)") do
                if values[name] and values[name][1]==old then values[name]=nil end
            end
        end
    end
    if not entry then return f end
    local current=definition(entry)
    if current[1]~=f[1] or current[3]~=f[3] or current[32]~=f[32] then return f end
    if next(values) then
        current[31]=transfer(current[31],values,false)
        if next(values) then return f end
    end
    for k=12,31 do f[k]=current[k] end
    return f
end

local function materialize(entry)
    if entry.fields then return restoreFormula(entry.fields) end
    return definition(entry)
end

local function id(mode,name,variant)
    return mode.."\t"..name.."\t"..tostring(variant or 0)
end

local function legacy(source)
    local i, entries = 1, {}
    local escapes = {n="\n",r="\r",t="\t",b="\b",f="\f",v="\v",a="\a",["\\"]="\\",['"']='"',["'"]="'"}
    local function take(pattern)
        local a,b = source:find("^"..pattern,i)
        if a then i=b+1 return source:sub(a,b) end
    end
    local function expect(test)
        return check(test,"Solo se admiten declaraciones literales de effector.create_fx.\nPosición "..i)
    end
    local function block()
        local equals=source:match("^%[(=*)%[",i)
        if not equals then return end
        i=i+#equals+2
        local close="]"..equals.."]"
        local last=expect(source:find(close,i,true))
        local text=source:sub(i,last-1):gsub("^\r?\n",""):gsub("\r\n","\n")
        i=last+#close
        return text
    end
    local function skip()
        take("%s*")
        while take("%-%-") do
            if not block() then take("[^\r\n]*") end
            take("%s*")
        end
    end
    local function literal()
        local multiline=block()
        if multiline then return multiline end
        if take("true") then return "1" end
        if take("false") then return "0" end
        local quote = expect(take("['\"]"))
        local buf = {}
        while true do
            local endpos = expect(source:find("["..quote.."\\\r\n]",i))
            buf[#buf+1] = source:sub(i,endpos-1)
            i=endpos
            if take(quote) then break end
            expect(take("\\"))
            local num = take("%d%d?%d?")
            if num then
                expect(tonumber(num) <= 255)
                buf[#buf+1]=string.char(tonumber(num))
            elseif take("z") then take("%s*")
            elseif take("x") then buf[#buf+1]=string.char(tonumber(expect(take("%x%x")),16))
            elseif take("\r?\n") then buf[#buf+1]="\n"
            else buf[#buf+1]=expect(escapes[take(".")]) end
        end
        return table.concat(buf)
    end
    take("\239\187\191")
    while i<=#source do
        skip()
        while take(";") do skip() end
        if i>#source then break end
        local decl=take("local%s+")
        local assigned=take("[%a_][%w_]*%s*=%s*")
        expect(not decl or assigned)
        expect(take("effector%s*%.%s*create_fx%s*%("))
        local f={}
        repeat
            skip()
            expect(#f<35)
            f[#f+1]=literal()
            skip()
        until not take(",")
        expect(take("%)") and #f>=31)
        f[2]=f[2]:gsub("_"," ")
        f[32], f[33], f[34], f[35] = f[32] or "Lua", f[33] or "0", f[34] or "0", f[35] or ""
        entries[#entries+1]=valid(f)
    end
    check(#entries>0, "El archivo no contiene efectos.")
    return entries
end

local function serialize(f)
    local tokens={}
    for k,s in ipairs(f) do
        if boolField[k] then tokens[k]=s=="1" and "true" or "false"
        else
            tokens[k]='"'..s:gsub("\\","\\\\"):gsub('"','\\"'):gsub("\n","\\n"):gsub("\r","\\r"):gsub("\t","\\t")..'"'
        end
    end
    return "effector.create_fx( "..table.concat(tokens,", ").." )"
end

local function database(data)
    local db = {prefs={}, personal={}, history={}, drafts={}}
    if not data then return db end
    local sum, pos = data:match("^KEK1\t(%d+)\n()")
    local bad = "Copia dañada o de otra versión."
    check(sum and tonumber(sum) == adler(data:sub(pos)), bad)
    local set
    for row in data:sub(pos):gmatch("[^\n]+") do
        local flag = row:sub(1,1)
        check(row:sub(2,2)=="\t",bad)
        local fields = split(row:sub(3))
        if flag=="P" then
            check(#fields==2,bad)
            db.prefs[fields[1]] = fields[2]
        elseif flag=="F" then
            valid(fields)
            local k=id(fields[1],fields[2])
            check(not db.personal[k],bad)
            db.personal[k]=fields
        elseif flag=="E" then
            valid(fields)
            check(not db.drafts[fields[1]],bad)
            db.drafts[fields[1]]=fields
        elseif flag=="H" then
            check(#fields==1 and fields[1]~="" and #db.history<10,bad)
            set={date=fields[1], effects={}, options={}}
            db.history[#db.history+1]=set
        elseif flag=="O" and set then
            check(#fields==2,bad)
            set.options[fields[1]]=fields[2]
        elseif flag=="D" and set then
            check(#set.effects<6,bad)
            for _,existing in ipairs(set.effects) do check(existing[1]~=fields[1],bad) end
            set.effects[#set.effects+1]=valid(fields)
        else error(bad,0) end
    end
    for _,h in ipairs(db.history) do check(#h.effects>0,bad) end
    return db
end

local function dump(db)
    local lines = {}
    for k,v in pairs(db.prefs) do lines[#lines+1]="P\t"..record({k,v}) end
    for _,f in pairs(db.personal) do lines[#lines+1]="F\t"..record(f) end
    for _,f in pairs(db.drafts or {}) do lines[#lines+1]="E\t"..record(f) end
    table.sort(lines)
    for _,set in ipairs(db.history) do
        lines[#lines+1]="H\t"..encode(set.date)
        local opts={}
        for k,v in pairs(set.options or {}) do opts[#opts+1]="O\t"..record({k,v}) end
        table.sort(opts)
        for _,row in ipairs(opts) do lines[#lines+1]=row end
        for _,f in ipairs(set.effects) do lines[#lines+1]="D\t"..record(f) end
    end
    local body = table.concat(lines,"\n").."\n"
    check(#body+32<=limit, "La biblioteca personal supera 16 MiB. Exporta algunos efectos y libera espacio.")
    return "KEK1\t"..adler(body).."\n"..body
end

local function replace(path, data, before, backup)
    local temp = path.."."..nonce()..".tmp"
    local function install(src, dest)
        local moved, why=os.rename(src,dest)
        if moved then return end
        if sep~="\\" or not exists(dest) then error(why,0) end
        local old=src..".old"
        check(not exists(old),"Archivo de recuperación en uso.")
        check(os.rename(dest,old))
        local ok,msg=os.rename(src,dest)
        if ok then os.remove(old) return end
        check(os.rename(old,dest),"Conserva la copia de recuperación en "..old)
        error(msg,0)
    end
    local function verify(src, bytes)
        write(src,bytes)
        check(read(src)==bytes,"La escritura no se pudo verificar.")
    end
    check(not exists(temp) and not exists(temp..".bak"), "Archivo temporal en uso.")
    local ok, msg = pcall(function()
        verify(temp,data)
        local current, why, code = read(path)
        check(current or not code or code==2,why)
        check(current == before,"El archivo cambió. Vuelve a abrir el macro.")
        if backup and current then
            verify(temp..".bak",current)
            install(temp..".bak",path..".bak")
        end
        install(temp,path)
    end)
    if not ok then
        os.remove(temp)
        os.remove(temp..".bak")
        error(msg,0)
    end
end

local choices

local function save(ctx, db)
    local data = dump(db)
    if data ~= ctx.previous then
        check(not ctx.blocked,"Se conserva la biblioteca dañada. Recupera una copia antes de guardar.")
        replace(ctx.path.db, data, ctx.previous, not ctx.recovered)
        ctx.previous, ctx.recovered = data, false
    end
    local previous=ctx.db
    ctx.db=db
    if db.personal ~= previous.personal then
        local old=ctx.choices
        ctx.choices={}
        for i,state in ipairs(ctx.plan and ctx.plan.phases or {}) do
            local m=modes[i]
            local e=old[m] and old[m].byName[state.label]
            local list=choices(ctx,m)
            if e then
                local label=list.byId[id(m,e.name,e.variant)]
                if not label and e.fields then
                    state.draft,state.use,ctx.plan.flow=nil,false,flows[4]
                end
                state.label=label or list.byId[id(m,e.name,1)] or list.byId[id(m,defaultName,1)]
            end
        end
    end
    cache.migration=nil
    cache.user={path=ctx.path.db,data=data,db=db,choices=ctx.choices}
    return true
end

local function yuzuPreferences(data)
    local values={}
    for row in data:gsub("^\239\187\191",""):gmatch("[^\r\n]+") do
        local key,value=row:match("^([%w_.]+)=(.*)$")
        if key then values[key]=decode(value) end
    end
    local bad="Configuración de Yuzu incompleta."
    check(values.schema=="1" and find(keys,values.edit_phase) and values.line_style and values.color_style
        and find(filters,values.tags_filter) and (find(flows,values.flow) or values.flow=="Todas las categorias"),bad)
    for _,k in ipairs({"linecomment","saveconfiguration","confirm_actions","optimize",
        "opt_strip_comments","opt_merge_sections","opt_remove_invisible"}) do
        check(values[k]=="true" or values[k]=="false",bad)
    end
    for i=1,4 do
        local alpha=tonumber(values["alpha_"..i.."a"])
        check(alpha and alpha>=0 and alpha<=255 and (values["color_"..i.."c"] or ""):match("^#%x%x%x%x%x%x$"),bad)
    end
    for _,key in ipairs(keys) do
        local prefix="phase."..key.."."
        local v=values[prefix.."variant"]
        check(not v or v=="" or v:match("^[1-9]%d*$"),bad)
        check(values[prefix.."choice"] and (values[prefix.."use"]=="true" or values[prefix.."use"]=="false"),
            "Faltan datos de una fase de Yuzu.")
    end
    return values
end

local function importYuzu(ctx, name, parse, max)
    local paths={join(ctx.path.user,"config/"..name)}
    if sep=="/" then paths[2]=ctx.path.user.."\\config\\"..name end
    local damaged
    for _,path in ipairs(paths) do
        for _,suffix in ipairs({"",".bak"}) do
            local file=path..suffix
            if exists(file) then
                local ok,result=pcall(function()
                    local bytes=check(read(file,max))
                    if parse==legacy and not bytes:match("%S") then return {} end
                    cache.migration=cache.migration or {}
                    local prior=cache.migration[name]
                    if prior and prior.bytes==bytes then return prior.values end
                    local values=parse(bytes)
                    cache.migration[name]={bytes=bytes,values=values}
                    return values
                end)
                if ok then
                    if suffix~="" then notice("Se importó la copia de seguridad de "..name..".") end
                    return result
                end
                damaged=result
            end
        end
    end
    if damaged then notice("Se conservó el archivo de Yuzu sin importar.\n"..name.."\n"..tostring(damaged)) end
end

local function loadUser(ctx)
    local path=ctx.path.db
    local loaded, data, why, code=pcall(read,path)
    if not loaded or not data and code and code~=2 then
        local ok,db=pcall(function() return database(check(read(path..".bak"))) end)
        local status=ok and "Se abrió la copia de seguridad en modo de lectura." or "Se abrió el catálogo de fábrica."
        notice("No se pudo leer "..path..".\n"..tostring(loaded and why or data).."\n"..status..
            "\nRevisa el archivo personal antes de guardar cambios.")
        ctx.blocked=true
        return ok and db or database()
    end
    ctx.previous=data
    if cache.user and cache.user.path==path and cache.user.data==data then
        ctx.choices=cache.user.choices
        return cache.user.db
    end
    if data or exists(path..".bak") then
        local ok,db=pcall(database,data or "")
        if not ok then
            ok,db=pcall(function() return database(check(read(path..".bak"))) end)
            if not ok then
                ctx.blocked=true
                notice("No se pudo recuperar la biblioteca personal.\nSe mantienen ambos archivos y se abre el catálogo de fábrica.")
                return database()
            end
            ctx.recovered=true
            notice("Se recuperaron los datos de la copia de seguridad. El original no era legible.")
        else
            cache.user={path=path,data=data,db=db,choices=ctx.choices}
        end
        return db
    end
    local db=database()
    db.prefs=importYuzu(ctx,"Kara-Effector-Yuzu.ini",yuzuPreferences,1048576) or {}
    local effects=importYuzu(ctx,"Kara-Effector-Yuzu-effects.lua",legacy) or {}
    local serial={}
    for _,f in ipairs(effects) do
        local original=id(f[1],f[2])
        local k=original
        if db.personal[k] then
            local n=serial[k] or 1
            local candidate=copy(f)
            repeat
                n=n+1
                candidate[2]=excerpt(f[2],496).." ("..n..")"
                k=id(f[1],candidate[2])
            until not db.personal[k]
            serial[original]=n
            db.personal[k]=candidate
        else db.personal[k]=f end
    end
    return db
end

choices = function(ctx,m)
    if ctx.choices[m] then return ctx.choices[m] end
    local entries, seen = {}, {}
    local function add(e)
        entries[#entries+1] = e
        seen[e.name]=(seen[e.name] or 0)+1
    end
    local personal={}
    for _,f in pairs(ctx.db.personal) do
        if f[1]==m then personal[#personal+1]={mode=m,name=f[2],fields=f,variant=0} end
    end
    if #personal==0 and cache.lists[m] then
        ctx.choices[m]=cache.lists[m]
        return ctx.choices[m]
    end
    for _,e in ipairs(cache.modes[m]) do add(e) end
    if #personal>0 then
        for _,e in ipairs(personal) do add(e) end
        table.sort(entries,function(a,b)
            local x,y = a.name:lower(), b.name:lower()
            if x~=y then return x<y end
            if a.name~=b.name then return a.name<b.name end
            return a.variant<b.variant
        end)
    end
    local list = {labels={}, byName={}, byId={}, entries=entries}
    for i, e in ipairs(entries) do
        local label = e.name
        label = excerpt(label,72)
        if e.fields then label = label.." [Personal]"
        elseif seen[e.name]>1 then label = label.." ["..e.variant.."]" end
        local shown, k = label, 1
        while list.byName[shown] do k=k+1 shown=label.." ("..k..")" end
        list.labels[i], list.byName[shown], list.byId[id(m,e.name,e.variant)] = shown, e, shown
    end
    if #personal==0 then cache.lists[m]=list end
    ctx.choices[m] = list
    return list
end

local function output(line)
    local effect = line.effect or ""
    return effect=="fx" or effect=="Effector [fx]" or effect=="Effector [fx] Config"
        or effect:match("^Effector %[fx%] | ") or effect:match("^Effector %[fx%] Config | ")
end

local function inspect(subs, selection)
    local ctx = {subs=subs, path=paths(), styles={}, names={}, targets={selected,all}, choices={}, selection={}, info={}}
    loadIndex(ctx.path.lib)
    ctx.db = loadUser(ctx)
    local seen = {}
    for _,i in ipairs(selection or {}) do
        local l = subs[i]
        if l and l.class=="dialogue" and not output(l) and not seen[i] then
            ctx.selection[#ctx.selection+1], seen[i] = i, true
            ctx.first = ctx.first or l.style
        end
    end
    table.sort(ctx.selection)
    for i=1,#subs do
        local l = subs[i]
        if l.class=="info" then ctx.info[l.key:lower()] = l.value
        elseif l.class=="style" then
            if not ctx.styles[l.name] then
                ctx.names[#ctx.names+1]=l.name
                ctx.targets[#ctx.targets+1]="Estilo · "..l.name
            end
            ctx.styles[l.name]=l
        elseif l.class=="dialogue" then ctx.dialogBase=i-1 break end
    end
    check(#ctx.names>0,"Este documento no tiene estilos.")
    local hasSize, width, height = pcall(function() return subs.script_resolution() end)
    if hasSize and width and height and width>0 and height>0 then ctx.w,ctx.h=width,height
    else ctx.w,ctx.h=tonumber(ctx.info.playresx) or 0,tonumber(ctx.info.playresy) or 0 end
    if ctx.w<=0 and ctx.h<=0 then ctx.w,ctx.h=384,288
    elseif ctx.w<=0 then ctx.w=ctx.h==1024 and 1280 or math.floor(ctx.h*4/3)
    elseif ctx.h<=0 then ctx.h=ctx.w==1280 and 1024 or math.floor(ctx.w*3/4) end
    return ctx
end

local function targets(ctx, subs, preview)
    if ctx.plan.line_style==selected then
        if preview then return {ctx.selection[1]} end
        return ctx.selection
    end
    local indices = {}
    for i=1,#subs do
        local l=subs[i]
        if l.class=="dialogue" and not l.comment and not output(l)
            and (ctx.plan.line_style==all or ctx.plan.line_style=="Estilo · "..l.style) then
            indices[#indices+1]=i
            if preview then break end
        end
    end
    return indices
end

local function rgb(ass)
    local hex=("00000000"..(ass:match("&[Hh](%x+)") or "")):sub(-8):upper()
    return "#"..hex:sub(7,8)..hex:sub(5,6)..hex:sub(3,4),tonumber(hex:sub(1,2),16)
end

local function ass(color, a)
    return ("&H%02X%s%s%s&"):format(tonumber(a),color:sub(6,7),color:sub(4,5),color:sub(2,3)):upper()
end

local function palette(p)
    local colors = {}
    for i=1,4 do colors[i]=ass(p["color_"..i.."c"],p["alpha_"..i.."a"]) end
    return colors
end

local function frameTime()
    if aegisub.ms_from_frame then
        local a,b = aegisub.ms_from_frame(1), aegisub.ms_from_frame(2)
        if a and b and b>a then
            local last = aegisub.ms_from_frame(101)
            if last and last>a then return (last-a)/100 end
            return b-a
        end
    end
    return 1001/24
end

local function pairWidths(text,measure)
    local changes,seen={},{}
    local prev
    for glyph in text:gmatch("[\1-\127\194-\244][\128-\191]*") do
        if prev and glyph~="\n" then
            local pair=prev..glyph
            if not seen[pair] then
                seen[pair]=true
                local delta=measure(pair)-measure(prev)-measure(glyph)
                if math.abs(delta)>0.0001 then changes[#changes+1]={pair=pair,delta=delta} end
            end
        end
        if glyph=="\n" then prev=nil else prev=glyph end
    end
    if #changes>0 then return changes end
end

local function readingMetrics(ctx,s,widths)
    local style=ctx.styles[s.name.."-furigana"]
    widths.ruby=widths.ruby or {}
    local measured=widths.ruby[s.name]
    if not measured then
        local colors={}
        if style then
            for i=1,4 do colors[i]=ass(rgb(style["color"..i])) end
        else
            style=copy(s)
            style.fontsize=s.fontsize/2
        end
        local _,height=aegisub.text_extents(style,"Mg")
        measured={style=style,height=height,colors=colors,glyphs={}}
        widths.ruby[s.name]=measured
    end
    return {height=measured.height,colors=measured.colors,advances={}},measured
end

local function metrics(ctx, l, widths, pairing)
    local s = check(ctx.styles[l.style], "Falta el estilo "..l.style..". Corrige la línea antes de generar.")
    local segmented = l.text:gsub("{[^}]*}","\1"):gsub("\\[Nn]","\n"):gsub("\\h","\194\160")
    local text = segmented:gsub("\1","")
    local ruby,reading
    if (text:find("|",1,true) or text:find("｜",1,true)) and l.text:find("\\[kK]") then
        ruby,reading=readingMetrics(ctx,s,widths)
        segmented=segmented:gsub("|","\1|\1"):gsub("｜","\1｜\1")
    end
    local advances, glyphs, colors, margins = {}, {}, {}, {}
    local kerning=false
    local measured=widths.styles[s.name]
    if not measured then
        measured={extents={}}
        widths.styles[s.name]=measured
    end
    if (s.spacing~=0 or widths.spacing) and not measured.tracking then
        local plain=copy(s)
        plain.spacing=0
        local reference=aegisub.text_extents(plain,"M")
        plain.spacing=10
        measured.tracking=(aegisub.text_extents(plain,"M")-reference)/10
    end
    local function measure(chunk)
        local m=measured.extents[chunk]
        if not m then
            m={aegisub.text_extents(s,chunk)}
            measured.extents[chunk]=m
        end
        return m[1],m[2],m[3]
    end
    local w,h,d,total,raw=0,0,0,0,0
    for part in (text.."\n"):gmatch("([^\n]*)\n") do
        local a,b,c = measure(part=="" and "Mg" or part)
        w,h,d = math.max(w,part=="" and 0 or a),math.max(h,b),math.max(d,c)
        if part~="" then total=total+a end
    end
    for part,sep in (segmented.."\1"):gmatch("([^\1\n]*)([\1\n])") do
        local first,sum=#advances+1,0
        for c in part:gmatch("[\1-\127\194-\244][\128-\191]*") do
            local width=measure(c)
            advances[#advances+1]=width
            glyphs[#glyphs+1]=width
            if ruby then
                local w=reading.glyphs[c] or aegisub.text_extents(reading.style,c)
                reading.glyphs[c]=w
                ruby.advances[#advances]=w
            end
            sum=sum+width
        end
        raw=raw+sum
        if sum>0 and #advances>first then
            local before,body,after=part:match("^([ \t]*)(.-)([ \t]*)$")
            local whole=body~="" and measure(body) or 0
            if before~="" then whole=whole+measure(before) end
            if after~="" then whole=whole+measure(after) end
            if math.abs(whole-sum)>0.0001 then
                kerning=true
                local factor=whole/sum
                for i=first,#advances do advances[i]=advances[i]*factor end
            end
        end
        if sep=="\n" then
            advances[#advances+1],glyphs[#glyphs+1]=0,0
            if ruby then ruby.advances[#advances]=0 end
        end
    end
    local adjustments
    if pairing and (kerning or math.abs(total-raw)>0.0001) then adjustments=pairWidths(text,measure) end
    for i=1,4 do colors[i]=ass(rgb(s["color"..i])) end
    for i, key in ipairs({"margin_l","margin_r","margin_t"}) do
        local margin = l[key] or 0
        margins[i] = margin>0 and margin or s[key] or 0
    end
    return {text=l.text,style=l.style,actor=l.actor or "",effect=l.effect or "",start=l.start_time,
        stop=l.end_time,layer=l.layer or 0,alignment=s.align, margins=margins, font=s.fontname,
        size=s.fontsize,sx=s.scale_x,sy=s.scale_y,spacing=s.spacing,tracking_scale=measured.tracking,angle=s.angle,
        outline=s.outline,shadow=s.shadow,bold=not not s.bold,italic=not not s.italic,
        underline=not not s.underline,strikeout=not not s.strikeout,
        glyphs=(kerning or adjustments) and glyphs or nil,kerning=adjustments,ruby=ruby,
        colors=colors,width=w,height=h>0 and h or s.fontsize,descent=d,advances=advances}
end

local function json(v)
    if type(v)=="string" then
        return '"'..v:gsub('[%z\1-\31\\"]',function(c) return ("\\u%04x"):format(c:byte()) end)..'"'
    elseif type(v)=="number" then return (tostring(v):gsub(",","."))
    elseif type(v)=="boolean" then return tostring(v) end
    local fields={}
    if v[1]~=nil or not next(v) then
        for i,item in ipairs(v) do fields[i]=json(item) end
        return "["..table.concat(fields,",").."]"
    end
    for k,item in pairs(v) do fields[#fields+1]='"'..k..'":'..json(item) end
    return "{"..table.concat(fields,",").."}"
end

local function gaps(a,b)
    if a and b and a.style==b.style then return b.start_time-a.end_time end
    return 0
end

local function contextLines(ctx,subs,indices,data,widths,pairing)
    local needOrder,dynamic=false,false
    local offsets,wanted={},{}
    local last=0
    for _,f in ipairs(data.effects) do
        local code=table.concat(f,"\n",11)
        if code:find("%f[%w_]ii%f[^%w_]") or code:find("index",1,true)
            or code:find("pretime",1,true) or code:find("posttime",1,true) then needOrder=true end
        for expression in code:gmatch("%f[%w_]linefx%s*%[([^%]]+)%]") do
            needOrder=true
            local key=expression:gsub("%s+",""):gsub("^line%.index","ii"):gsub("^l%.index","ii")
            local offset=key:match("^ii([+%-]%d+)$")
            if offset then offsets[tonumber(offset)]=true
            elseif key:match("^%d+$") then
                local n=tonumber(key)
                wanted[n]=true
                last=math.max(last,n)
            elseif key~="ii" and not key:find("^line_subindex%[") then dynamic=true end
        end
    end
    if not needOrder then return end
    local order,intervals,selectedRows={},{},{}
    local prev,chosen=nil,1
    for i=(ctx.dialogBase or 0)+1,#subs do
        if i%256==0 then progress() end
        local l=subs[i]
        if l.class=="dialogue" and not output(l) then
            local ordinal=#order+1
            order[ordinal],intervals[ordinal]=i,gaps(prev,l)
            if i==indices[chosen] then
                selectedRows[ordinal]=chosen
                for offset in pairs(offsets) do
                    wanted[ordinal+offset]=true
                    last=math.max(last,ordinal+offset)
                end
                last=math.max(last,ordinal)
                chosen=chosen+1
            end
            if not dynamic and chosen>#indices and ordinal>last then break end
            prev=l
        end
    end
    for ordinal,i in ipairs(order) do
        local row=data.lines[selectedRows[ordinal]]
        if not row and (dynamic or wanted[ordinal]) then
            if ordinal%32==0 then progress() end
            local l=subs[i]
            if ctx.styles[l.style] then
                row=metrics(ctx,l,widths,pairing)
                data.neighbors[#data.neighbors+1]=row
            end
        end
        if row then row.ordinal,row.pre,row.post=ordinal,intervals[ordinal],intervals[ordinal+1] or 0 end
    end
end

local function request(ctx, subs, indices, effects, syntaxOnly, controlsOnly)
    local p = ctx.plan
    local data = {version=1,width=ctx.w,height=ctx.h,frame=frameTime(),seed=p.seed,
        filter=p.tags_filter==filters[2],strip=p.optimize and p.opt_strip_comments,
        merge=p.optimize and p.opt_merge_sections,trim=p.optimize and p.opt_remove_invisible,
        colors=palette(p),effects=effects,lines={},neighbors={},details=true,syntax_only=syntaxOnly or false}
    if controlsOnly then data.controls_only=true end
    if syntaxOnly then return json(data) end
    local widths,pairing={styles={}},false
    for _,f in ipairs(effects) do
        local source=table.concat(f,"\n",12,31)
        if source:find("fsp",1,true) then widths.spacing=true end
        if f[3]:find("Word",1,true) or f[22]:find("chars",1,true) or
                source:find("text%.[%w_]+%s*%(") or source:find("aegisub%.width%s*%(") then
            pairing=true
        end
    end
    progress("Midiendo el texto con Aegisub",0)
    for i,index in ipairs(indices) do
        if i%32==0 then progress(nil,30*i/#indices) end
        data.lines[i]=metrics(ctx,subs[index],widths,pairing)
        data.lines[i].row=index-(ctx.dialogBase or 0)
    end
    contextLines(ctx,subs,indices,data,widths,pairing)
    local body=json(data)
    check(#body<67108864,"La solicitud supera 64 MiB. Reduce la selección.")
    return body
end

local function quoted(path)
    check(not path:find("%c"),"Ruta no válida.")
    if sep=="\\" then
        check(not path:find('["%%!]'), "La ruta de Windows contiene un carácter no compatible con cmd.exe.")
        return '"'..path..'"'
    end
    return "'"..path:gsub("'","'\\''").."'"
end

local parameterUnits={
    r="r · relativo a 1280 px",f="f · fotogramas",
    li="li · entrada (ms)",lo="lo · salida (ms)",
    mid1="mid1 · hacia el centro (ms)",mid2="mid2 · hacia los lados (ms)",
    lis="lis · inicio de sílaba (ms)",los="los · fin de sílaba (ms)",
    liw="liw · inicio de palabra (ms)",low="low · fin de palabra (ms)"
}

local function results(stream, indices, effects, controlsOnly)
    local rows, done, skipped, bytes = {}, false, 0, 0
    for row in stream:lines() do
        if #rows%128==0 then progress() end
        bytes = bytes+#row
        check(not done and bytes<=135266304, "Respuesta inesperada del motor.")
        local r=split((row:gsub("\r$","")))
        if r[1]=="ERROR" then error(r[2],0)
        elseif r[1]=="DONE" then
            check((#r==3 or #r==4 and #r[4]<=16384) and tonumber(r[2])==#rows and r[3]:match("^%d+$"), "La respuesta quedó incompleta.")
            done,skipped=true,tonumber(r[3])
            rows.details=r[4]
        elseif controlsOnly then
            local line,at=tonumber(r[2]),tonumber(r[4])
            local value,unit=r[5],r[6]
            local previous=rows[#rows]
            check(#r==6 and r[1]=="PARAM" and line and line>=1 and line%1==0 and r[3]:match("^[%a_][%w_]*$")
                and at and at%1==0 and at>=1 and (not previous or at>=previous.at+#previous.raw)
                and (unit=="" or unit=="bool" and (value=="true" or value=="false") or parameterUnits[unit]
                    and effects[1][31]:sub(at+#value,at+#value+#unit-1)==unit)
                and value~="" and effects[1][31]:sub(at,at+#value-1)==value,"Parámetro no reconocido en la respuesta del motor.")
            rows[#rows+1]={name=r[3],line=line,at=at,raw=value,unit=unit}
        else
            check(#rows<250000 and #r==10 and (r[1]=="A" or r[1]=="M"), "Formato de salida no reconocido.")
            for j=2,6 do
                r[j]=tonumber(r[j])
                check(r[j] and r[j]%1==0 and r[j]>=0 and r[j]<=2147483647,"Dato numérico inválido.")
            end
            check(indices[r[2]] and effects[r[3]] and r[4]<=r[5] and not r[10]:find("%z"),
                "El motor devolvió una línea no válida.")
            rows[#rows+1]=r
        end
    end
    check(done,"El motor no terminó. Comprueba el paquete, la arquitectura y el permiso de ejecución de ke-k.")
    return rows, skipped
end

local function run(ctx, body, indices, effects, controlsOnly)
    local input = ctx.path.db.."."..nonce()..".job"
    local outputPath = input..".out"
    check(not exists(input) and not exists(outputPath),"Archivo temporal en uso.")
    local function generate()
        write(input,body)
        progress(controlsOnly and "Leyendo parámetros" or "Generando en KE-K",35)
        local command = quoted(ctx.path.exe).." < "..quoted(input)
        local function cmdline(cmd) return sep=="\\" and '"'..cmd..'"' or cmd end
        local pipe, stream
        if io.popen and not (sep=="\\" and command:find("[\128-\255]") and os.execute) then
            pipe, stream = pcall(io.popen,cmdline(command),"r")
            if not pipe then stream=nil end
        end
        if not stream then
            check(os.execute,"Aegisub no permite ejecutar programas locales.")
            os.execute(cmdline(command.." > "..quoted(outputPath)))
            stream=check(io.open(outputPath,"rb"),"No se pudo iniciar el motor.")
        end
        local ok, rows, skipped = pcall(results,stream,indices,effects,controlsOnly)
        local closed, why = stream:close()
        if not ok then error(rows,0) end
        check(closed,why or "El proceso terminó con un error.")
        return rows,skipped
    end
    local ok, rows, skipped = pcall(generate)
    os.remove(input)
    os.remove(outputPath)
    if not ok then error(rows,0) end
    return rows,skipped
end

local function apply(ctx, subs, indices, effects, rows, preview)
    local source, touched, modified, selection = {}, {}, {}, {}
    local before, runId = #subs, nonce()
    local function clean(s) return (s:gsub("[\r\n,]+"," "):gsub("%s+"," ")) end
    local function commit()
        progress(#rows==1 and "Añadiendo una línea" or "Añadiendo "..#rows.." líneas",65)
        for n,r in ipairs(rows) do
            if n%64==0 then progress(nil,65+30*n/#rows) end
            local i=indices[r[2]]
            if not source[i] then source[i]=subs[i] end
            local line=copy(source[i])
            local f=effects[r[3]]
            if f[3]=="Furi" and f[33]~="1" and f[2]~="raw" and ctx.styles[line.style.."-furigana"] then
                line.style=line.style.."-furigana"
            end
            line.start_time,line.end_time,line.layer,line.text=r[4],r[5],r[6],r[10]
            if r[7]~="" then line.actor=clean(r[7]) end
            if r[1]=="M" and not preview and not modified[i] then
                touched[i],modified[i]=true,true
                subs[i]=line
                selection[#selection+1]=i
            else
                line.comment=false
                line.effect=("Effector [fx] | %s | version:KE-K-%s | source:%d | output:%d"):format(
                    clean(f[2]),script_version,i,n)
                if r[8]~="" then line.effect=line.effect.." | effect:"..clean(r[8]) end
                if r[9]~="" then line.effect=line.effect.." | note:"..clean(r[9]) end
                line.effect=line.effect.." | run:"..runId
                subs.append(line)
                selection[#selection+1]=#subs
            end
        end
        if not preview and ctx.plan.linecomment then
            for i,original in pairs(source) do
                if not modified[i] and not original.comment then
                    local l=copy(original)
                    l.comment=true
                    touched[i]=true
                    subs[i]=l
                end
            end
        end
        progress(nil,100)
        aegisub.set_undo_point(script_name..(preview and " · Probar 1 línea" or ""))
    end
    local ok, msg=pcall(commit)
    if not ok then
        for i=#subs,before+1,-1 do subs.delete(i) end
        for i in pairs(touched) do subs[i]=source[i] end
        error(msg,0)
    end
    table.sort(selection)
    return selection
end

local defaults = {
    flow=flows[1], edit_phase="intro", line_style=selected, tags_filter=filters[1], color_style="",
    color_1c="#FFFFFF",color_2c="#FF0000",color_3c="#000000",color_4c="#000000",
    alpha_1a=0,alpha_2a=0,alpha_3a=0,alpha_4a=0,
    linecomment=true, saveconfiguration=true, confirm_actions=true, optimize=true, lock_seed=false,
    opt_strip_comments=false,opt_merge_sections=true,opt_remove_invisible=true,history=true,
}

local function newPlan(ctx,prefs)
    local p = copy(defaults)
    p.phases={}
    p.seed=adler(nonce())%2147483648
    for k,v in pairs(defaults) do
        local value=prefs[k]
        if value~=nil then
            if type(v)=="boolean" then p[k]=value=="true"
            elseif type(v)=="number" then p[k]=math.floor(math.min(255,math.max(0,tonumber(value) or 0)))
            elseif k:match("^color_%dc$") then
                if value:match("^#%x%x%x%x%x%x$") then p[k]=value end
            else p[k]=value end
        end
    end
    local fixed=tonumber(prefs.seed)
    if p.lock_seed and fixed and fixed>=0 and fixed<=2147483647 then p.seed=math.floor(fixed) end
    if not ctx.styles[p.color_style] then p.color_style=ctx.styles[ctx.first] and ctx.first or ctx.names[1] end
    if p.line_style=="All Lines" then p.line_style=all
    elseif ctx.styles[p.line_style] then p.line_style="Estilo · "..p.line_style end
    if not find(ctx.targets,p.line_style) then p.line_style=selected end
    if p.flow=="Todas las categorias" then p.flow=flows[3] end
    if not find(flows,p.flow) then p.flow=flows[4] end
    if not find(filters,p.tags_filter) then p.tags_filter=filters[1] end
    if not find(keys,p.edit_phase) then p.edit_phase=keys[1] end
    for i,m in ipairs(modes) do
        local prefix="phase."..keys[i].."."
        local list=choices(ctx,m)
        local name=(prefs[prefix.."choice"] or defaultName):gsub("_"," ")
        local variant=tonumber(prefs[prefix.."variant"])
        local label=variant and list.byId[id(m,name,variant)]
        label=label or list.byId[id(m,name)] or list.byId[id(m,name,1)] or list.byId[id(m,defaultName,1)]
        local use=prefs[prefix.."use"]
        local draft=prefs==ctx.db.prefs and ctx.db.drafts and ctx.db.drafts[m]
        p.phases[i]={label=label,use=use=="true" or use==nil and i<=3,draft=draft and restoreFormula(draft) or nil}
    end
    return p
end

local function remember(ctx,effects)
    local p=ctx.plan
    local db={prefs={},personal=ctx.db.personal,history=copy(ctx.db.history),drafts={}}
    local saved={seed=tostring(p.seed),tags_filter=p.tags_filter,color_style=p.color_style}
    for k in pairs(defaults) do
        if k:match("^color_") or k:match("^alpha_") or k:match("^opt") then saved[k]=tostring(p[k]) end
    end
    for i,m in ipairs(modes) do
        local state=p.phases[i]
        local entry=choices(ctx,m).byName[state.label]
        saved[m]=tostring(entry.variant)
        if state.draft and p.saveconfiguration then db.drafts[m]=copy(state.draft) end
    end
    if p.saveconfiguration then
        for k in pairs(defaults) do db.prefs[k]=tostring(p[k]) end
        if p.lock_seed then db.prefs.seed=tostring(p.seed) end
        for i,m in ipairs(modes) do
            local prefix="phase."..keys[i].."."
            local phase=p.phases[i]
            local e=choices(ctx,m).byName[phase.label]
            db.prefs[prefix.."choice"]=e.name
            db.prefs[prefix.."variant"]=tostring(e.variant)
            db.prefs[prefix.."use"]=tostring(phase.use)
        end
    else
        db.prefs.saveconfiguration="false"
        db.prefs.history=tostring(p.history)
    end
    if p.history then
        table.insert(db.history,1,{date=os.date("%Y-%m-%d %H:%M:%S"),effects=copy(effects),options=saved})
        while #db.history>10 do table.remove(db.history) end
    end
    save(ctx,db)
end

local function sourceKey(ctx, subs, index)
    local line=index and subs[index]
    if not line or line.class~="dialogue" or output(line) then return end
    local name=aegisub.file_name and aegisub.file_name() or ""
    local folder=aegisub.decode_path("?script")
    return record({folder or "",name or "",ctx.w,ctx.h,index,line.style,line.start_time,line.end_time,
        line.actor or "",line.effect or "",line.text})
end

local function resume(ctx,subs)
    local last=cache.preview
    if not last then return end
    cache.preview=nil
    if ctx.previous~=last.revision or ctx.blocked or ctx.recovered or
        not ctx.styles[last.plan.color_style] or not find(ctx.targets,last.plan.line_style) then return end
    local current=ctx.plan
    ctx.plan=last.plan
    local first=targets(ctx,subs,true)[1]
    if first and sourceKey(ctx,subs,first)==last.source then
        for i,state in ipairs(ctx.plan.phases) do
            if not choices(ctx,modes[i]).byName[state.label] then ctx.plan=current return end
        end
        ctx.resumed=true
    else ctx.plan=current end
end

local function noOutput(effects,details)
    if not details and #effects==1 and effects[1][3]=="Furi" then
        return "Sin resultados. Furi necesita lecturas en las sílabas, por ejemplo {\\k50}空|そら."
    end
    if details then return "Sin resultados.\n\n"..details end
    return "Sin resultados. Revisa la plantilla y los bucles.\n"..
        "Comprueba que las sílabas quepan en el diálogo y haya tiempo para la entrada o el cierre."
end

local function confirmOutput(ctx,indices,rows,skipped,summary,preview)
    local plan=ctx.plan
    local phases,seen,modified={},{},{}
    local count,changed=0,0
    for n,row in ipairs(rows) do
        if n%4096==0 then progress() end
        local key,phase=row[2],row[3]
        phases[phase]=(phases[phase] or 0)+1
        if not seen[key] then
            seen[key]=true
            count=count+1
        end
        if not preview and row[1]=="M" and not modified[key] then
            modified[key]=true
            changed=changed+1
        end
    end
    local empty=false
    for i,name in ipairs(summary) do
        if not phases[i] then empty=true end
        summary[i]=(phases[i] and tostring(phases[i]) or "Sin resultados").." · "..name
    end
    local scope=#indices==1 and "Diálogo "..(indices[1]-(ctx.dialogBase or 0))
        or count.." de "..#indices.." diálogos con resultados"
    local report={plan.line_style.." · "..scope}
    if preview then
        report[#report+1]=#rows==1 and "Se añadirá una línea de prueba. Usa Deshacer para retirarla."
            or "Se añadirán "..#rows.." líneas de prueba. Usa Deshacer para retirarlas."
    else
        local commented=0
        if plan.linecomment then
            for key in pairs(seen) do
                if not modified[key] and not ctx.subs[indices[key]].comment then commented=commented+1 end
            end
        end
        report[#report+1]=("Líneas nuevas · %d\nOriginales modificados · %d\nOriginales que se comentarán · %d"):format(
            #rows-changed,changed,commented)
    end
    if skipped>0 then report[#report+1]="Eventos omitidos · "..skipped end
    report[#report+1]="\n"..table.concat(summary,"\n")
    local omissions=rows.details
    if omissions and (empty or count<#indices) then
        report[#report+1]="\n"..omissions
        omissions=nil
    end
    return notice(table.concat(report,"\n"),preview and "Probar" or "Aplicar",nil,omissions)
end

local function generate(ctx,subs,preview)
    local p, effects, summary = ctx.plan,{},{}
    local indices=targets(ctx,subs,preview)
    check(#indices>0,"No hay diálogos de origen en el destino elegido. Las líneas generadas se excluyen.")
    for i,phase in ipairs(p.phases) do
        if phase.use then
            local entry=choices(ctx,modes[i]).byName[phase.label]
            local f=phase.draft or materialize(entry)
            effects[#effects+1]=f
            local note=phase.draft and " (editado)" or entry.fields and record(f)~=record(entry.fields) and " (adaptado)" or ""
            summary[#summary+1]=phases[i].." · "..f[2]..note
                ..(f[33]=="1" and not preview and " · modifica el original" or "")
        end
    end
    check(#effects>0,"Activa al menos una fase.")
    local rows,skipped=run(ctx,request(ctx,subs,indices,effects),indices,effects)
    if #rows==0 then error(noOutput(effects,rows.details),0) end
    if p.confirm_actions and not confirmOutput(ctx,indices,rows,skipped,summary,preview) then return end
    local source=preview and sourceKey(ctx,subs,indices[1])
    local selection=apply(ctx,subs,indices,effects,rows,preview)
    cache.preview=nil
    if preview and source then
        cache.preview={source=source,plan=copy(p),revision=ctx.previous}
    elseif not preview then
        local ok, msg=pcall(remember,ctx,effects)
        if not ok then notice("Se aplicaron los efectos. No se pudo guardar la configuración.\n"..tostring(msg)) end
    end
    return selection
end

local function panel()
    local ui={}
    local function add(kind,key,value,x,y,w,h,list,label)
        local c={class=kind,name=key,x=x,y=y,width=w or 1,height=h or 1,items=list,label=label}
        if kind=="label" then c.label=value
        elseif kind=="edit" or kind=="textbox" then c.text=value
        else c.value=value end
        if kind=="intedit" then c.min,c.max=0,255 end
        ui[#ui+1]=c
        return c
    end
    return ui, add
end

local function options(ctx)
    local ui,add=panel()
    local p=ctx.plan
    add("label",nil,"Filtro",0,0,2)
    add("dropdown","tags_filter",p.tags_filter,2,0,6,1,filters)
    local function option(k,txt,x,y)
        add("checkbox",k,p[k],x,y,5,1,nil,txt)
    end
    option("linecomment","Comentar originales",0,1)
    option("confirm_actions","Confirmar antes de generar",5,1)
    option("saveconfiguration","Recordar preferencias",0,2)
    option("history","Conservar las últimas 10 aplicaciones",5,2)
    option("optimize","Optimizar resultados nuevos",0,3)
    option("opt_strip_comments","Quitar anotaciones",5,3)
    option("opt_merge_sections","Unir bloques de etiquetas",0,4)
    option("opt_remove_invisible","Quitar líneas vacías o sin duración",5,4)
    add("label",nil,"Semilla aleatoria",0,5,3)
    local seed=add("intedit","seed",p.seed,3,5,4)
    seed.max=2147483647
    add("checkbox","lock_seed",p.lock_seed,7,5,3,1,nil,"Reutilizar semilla").hint="Recordar preferencias conserva la semilla para la próxima aplicación."
    local button,r=dialog(ui,{"Aceptar","Otra semilla","Restablecer","Cancelar"})
    if button=="Aceptar" or button=="Otra semilla" then
        for k,v in pairs(r) do p[k]=v end
        if button=="Otra semilla" then p.seed=adler(nonce())%2147483648 end
    elseif button=="Restablecer" and notice("Se descartarán las opciones, las fases y los borradores guardados.\nSe conservarán los efectos personales y el historial.","Restablecer") then
        save(ctx,{prefs={},personal=ctx.db.personal,history=ctx.db.history,drafts={}})
        ctx.plan=newPlan(ctx,{})
        ctx.resumed,cache.preview=false,nil
    end
end

local function adaptCode(s, rewrite)
    local chunks, offset, scan = {}, 1, 1
    while true do
        local start = s:find("['\"%[%-]",scan)
        if not start then break end
        local c = s:sub(start,start)
        local comment = c=="-" and s:sub(start,start+1)=="--"
        local pos = comment and start+2 or start
        local brackets = s:match("^%[(=*)%[",pos)
        local stop
        if brackets then
            local close = "]"..brackets.."]"
            stop = (s:find(close,pos+#brackets+2,true) or #s)+#close
        elseif comment then
            stop = s:find("[\r\n]",pos) or #s+1
        elseif c=="'" or c=='"' then
            stop=start+1
            while stop<=#s do
                stop=s:find("["..c.."\\]",stop) or #s+1
                if s:sub(stop,stop)==c then stop=stop+1 break end
                stop=stop+2
            end
        end
        if stop then
            chunks[#chunks+1]=rewrite(s:sub(offset,start-1))
            chunks[#chunks+1]=s:sub(start,stop-1)
            offset,scan=stop,stop
        else scan=start+1 end
    end
    chunks[#chunks+1]=rewrite(s:sub(offset))
    return table.concat(chunks)
end

local function retarget(f)
    local map={Char="char",["Translation Char"]="char",Syl="syl",["Syl Multi"]="syl",
        ["Convert to Hiragana"]="hira",["Convert to Katakana"]="kata",["Convert to Romaji"]="roma",
        Furi="furi",Word="word",["Translation Word"]="word"}
    local objects={line=true,syl=true,char=true,hira=true,kata=true,roma=true,furi=true,word=true}
    local target=map[f[3]] or "line"
    local function rewrite(s)
        return (s:gsub("([%a_][%w_]*)%.([%a_][%w_]*)",function(obj,prop)
            if not objects[obj] then return obj.."."..prop end
            if prop=="kara" then return "line.kara" end
            if obj=="line" and (prop=="start_time" or prop=="end_time" or prop=="layer" or prop=="style"
                or prop=="actor" or prop=="effect" or prop=="fontname" or prop=="fontsize" or prop=="index"
                or prop=="pretime" or prop=="posttime" or prop=="char" or prop=="syl" or prop=="word"
                or prop:match("^margin_") or prop:match("^color") or prop:match("^alpha")) then return "line."..prop end
            if target=="line" and prop=="start_time" then return "0" end
            if target=="line" and prop=="end_time" then return "line.dur" end
            if prop=="widtht" then prop="width" end
            if prop=="text" or prop=="text_stripped" then prop=target=="line" and "text_stripped" or "text" end
            return target.."."..prop
        end))
    end
    for i=12,31 do f[i]=adaptCode(f[i],rewrite) end
end

local function checkSyntax(ctx,f)
    valid(f)
    run(ctx,request(ctx,ctx.subs,{},{f},true),{},{f})
    return true
end

local function checkEffect(ctx,f,whole,quiet)
    valid(f)
    local indices=targets(ctx,ctx.subs,not whole)
    if #indices==0 then
        checkSyntax(ctx,f)
        if quiet then return true end
        notice("Sintaxis válida. Elige un diálogo para comprobar tiempos, variables y etiquetas.")
        return
    end
    local rows,skipped=run(ctx,request(ctx,ctx.subs,indices,{f}),indices,{f})
    if quiet then return true end
    local samples={}
    for i=1,math.min(4,#rows) do
        local row=rows[i]
        local n=indices[row[2]]-(ctx.dialogBase or 0)
        samples[i]=("Diálogo %d · %d–%d ms · capa %d\n%s"):format(n,row[4],row[5],row[6],excerpt(row[10],660))
    end
    if #rows==0 then samples[1]=noOutput({f},rows.details)
    elseif rows.details then table.insert(samples,1,rows.details) end
    local scope=whole and (#indices..(#indices==1 and " diálogo" or " diálogos")) or "Primer diálogo"
    local results=#rows..(#rows==1 and " resultado" or " resultados")
    local omissions=skipped..(skipped==1 and " omitido" or " omitidos")
    local title=table.concat({scope,results,omissions,"Documento sin cambios"}," · ")
    local action
    if not whole and (ctx.plan.line_style~=selected or #ctx.selection>1) then action="Comprobar destino" end
    if notice(table.concat(samples,"\n\n"),action,title) then checkEffect(ctx,f,true) end
end

local function parameterDraft(original,items)
    local source=original[31]
    local parts,first={},1
    for _,item in ipairs(items) do
        local value=item.value
        if item.unit=="bool" then
            value=value and "true" or "false"
        elseif value~=item.raw then
            value=value:match("^%s*(.-)%s*$"):gsub(",","."):gsub("^%+([%d%.])","%1"):gsub("^(%-?%d+)%.$","%1")
            local n=tonumber(value)
            check(#value<=64 and value:match("^[%d%.eE%+%-]+$") and n and n==n and math.abs(n)<=2147483647,
                ("Variables y funciones · línea %d\n%s necesita un número entre -2147483647 y 2147483647. "..
                "Escribe solo el valor, por ejemplo 1,5. Se conserva la unidad."):format(item.line,item.name))
        end
        parts[#parts+1]=source:sub(first,item.at-1)
        parts[#parts+1]=value
        first=item.at+#item.raw
    end
    parts[#parts+1]=source:sub(first)
    local draft=copy(original)
    draft[31]=table.concat(parts)
    return draft
end

local function parameterPage(items,problem,first)
    local lines,fields={},{}
    for row,source in problem:gmatch("Variables y funciones · línea (%d+)\n([^\n]+)") do
        local name=source:gsub("^local%s+",""):match("^([%w_]+)")
        local line=tonumber(row)
        lines[line]=true
        if name then fields[name]=line end
    end
    local target,priority,single=nil,0,false
    for i,item in ipairs(items) do
        local changed=tostring(item.value)~=item.raw
        local score=fields[item.name]==item.line and 4 or (lines[item.line] and 1 or 0)
        if changed then score=score+2 end
        if score>priority then target,priority,single=i,score,true
        elseif score==priority then single=false end
    end
    local precise=single and priority>=4
    return target and (target-(target-1)%8) or first,precise and items[target] or nil
end

local function parameterHints(f)
    local hints={}
    local function mark(name,unit)
        if not unit or not name or not name:match("^[%a_][%w_]*$") then return end
        if hints[name]==nil or hints[name]==unit then hints[name]=unit else hints[name]=false end
    end
    local function time(expr)
        if not expr then return end
        local name,scale=expr:match("^%-?([%a_][%w_]*)[%*/]([%d%.]+)$")
        if not name then scale,name=expr:match("^%-?([%d%.]+)%*([%a_][%w_]*)$") end
        mark(tonumber(scale) and name or expr,"ms")
        for item in (expr..","):gmatch("[%+%-]([%a_][%w_]*)%f[,%+%-]") do mark(item,"ms") end
    end
    local alpha,scale="alfa · 0–255","factor de escala"
    local roles={
        ["time_edges"]={"ms"},
        ["tag.oscill"]={"ms","ms"},
        ["tag.oscill_fr"]={"grados","frecuencia"},
        ["text.highlights"]={"luces · 1–1024",alpha},
        ["shape.animated"]={"ms","ms",false,scale},
        ["shape.jump"]={false,false,"ms","ms","ms"},
        ["shape.rmove"]={false,false,"ms","ms","aceleración"},
        ["shape.array"]={false,"figuras","grados","separación"},
        ["shape.lightning"]={"longitud","paso mínimo","paso máximo","amplitud","grosor"},
        ["shape.wave"]={false,"paso",false,"amplitud","frecuencia"},
        ["shape.noise"]={false,"dibujos",scale,scale,"desplazamiento","desplazamiento"},
        ["shape.noise_frame"]={false,"dibujos · 1–1024",scale,"desplazamiento","índice",scale}
    }
    local source=table.concat(f,"\n",12,31)
    for call,at in source:gmatch("%f[%w_%.]([%a_][%w_%.]*)%s*()%(") do
        local uses=roles[call]
        local args=uses and source:match("^%b()",at)
        if args then
            local flat=args:sub(2,-2):gsub("%b()","()"):gsub("%b{}","{}"):gsub("%s+","")
            local i=1
            for value in (flat..","):gmatch("([^,]*),") do
                if uses[i]=="ms" then time(value) else mark(value,uses[i]) end
                i=i+1
                if i>#uses then break end
            end
        end
    end
    source=source:gsub("[ \t]","")
    for _,i in ipairs({12,13,26}) do
        for expr in f[i]:gsub("%s+",""):gmatch("[^,]+") do time(expr) end
    end
    for a,b in source:gmatch("\\fad%(([^,()]+),([^,()]+)%)") do time(a) time(b) end
    for a,b in source:gmatch("\\te?%(([^,()]+),([^,()]+),") do time(a) time(b) end
    for args in source:gmatch("\\move(%b())") do
        local a,b=args:sub(2,-2):gsub("%b()","()"):match("^[^,]+,[^,]+,[^,]+,[^,]+,([^,]+),([^,]+)$")
        time(a)
        time(b)
    end
    for name,op,unit in source:gmatch("\\fr[xyz]?t?%(%-?([%w_]+)([%*%)])([^\\,%)]*)") do
        local duration=op=="*" and unit:match("^[%w_]+%.([%w_]+)")
        mark(name,(duration=="start_time" or duration=="end_time" or duration=="dur") and "grados/ms" or "grados")
    end
    for name in source:gmatch("%f[%w_]rad%(([%w_]+)%)") do mark(name,"grados") end
    for name in source:gmatch("\\fscx?y?r%(([%w_]+)%)") do mark(name,scale) end
    for name in source:gmatch("\\blur%(([%w_]+)%)") do mark(name,"desenfoque") end
    for name in source:gmatch("math%.min%(([%w_]+),[%w_]+%.dur[%)/]") do mark(name,"ms") end
    for name in source:gmatch("math%.min%(([%w_]+),math%.max%(0,[%w_]+%.dur[%-%)]") do mark(name,"ms") end
    for _,tag in ipairs({"alpha","[1-4]a"}) do
        for name in source:gmatch("\\"..tag.."%(([%w_]+)%)") do mark(name,alpha) end
        for list in source:gmatch("\\"..tag.."[%+%-]?{([^{}]*)}") do
            for name in list:gmatch("[^,]+") do mark(name,alpha) end
        end
    end
    mark(f[27]:match("^%s*([%w_]+)%s*$") or f[27]:match("%sor%s+([%w_]+)%s*$"),"bucles")
    local axes={}
    for name,axis in source:gmatch("%f[%w_%.]([%a_][%w_]*)%*[%d%.%*]*[%a_][%w_]*%.([%w_]+)") do
        if (axis=="width" or axis=="height") and hints[name]==nil then
            local label=axis=="width" and "× ancho" or "× alto"
            axes[name]=axes[name] and axes[name]~=label and "× ancho y alto" or label
        end
    end
    for name,label in pairs(axes) do mark(name,label) end
    return hints
end

local function parameterInput(add,item,key,y,width)
    if item.unit=="bool" then
        add("checkbox",key,item.value,11,y,width+7,1,nil,"Activado")
    else
        add("edit",key,item.value,11,y,width).hint="Escribe solo el número. Puedes usar coma o punto decimal."
        add("label",nil,item.hint or "—",11+width,y,7)
    end
end

local function correctParameter(item,action,problem)
    if not item then notice(problem) return false end
    local ui,add=panel()
    add("label",nil,"Revisa "..excerpt(item.name,44).." · línea "..item.line,0,0,42)
    add("label",nil,"Valor",0,1,11)
    parameterInput(add,item,"value",1,24)
    add("textbox","details",excerpt(problem,24576),0,2,42,9)
    local b,r=dialog(ui,{action,"Cerrar"})
    if b~=action or r.value==item.value then return false end
    item.value=r.value
    return true
end

local function editParameters(ctx,original)
    local items=run(ctx,request(ctx,ctx.subs,{},{original},true,true),{},{original},true)
    if #items==0 then
        notice("Esta fase no tiene parámetros simples. Puedes editar las expresiones en Variables.")
        return original
    end
    local hints=parameterHints(original)
    for _,item in ipairs(items) do item.hint=parameterUnits[item.unit] or hints[item.name] end
    local first=1
    local function validate(action)
        local draft=parameterDraft(original,items)
        if action=="Aceptar" and draft[31]==original[31] then return draft end
        if checkEffect(ctx,draft,false,action=="Aceptar") then return draft end
    end
    local function reset()
        for _,item in ipairs(items) do
            item.value=item.raw
            if item.unit=="bool" then item.value=item.raw=="true" end
        end
    end
    reset()
    while true do
        local ui,add=panel()
        local last=math.min(first+7,#items)
        local page=#items>8 and (" · %d–%d de %d"):format(first,last,#items) or ""
        add("label",nil,"Parámetros · "..phases[find(modes,original[1])].." · "..excerpt(original[2],54)..page,0,0,24)
        add("label",nil,"Línea",0,1,3)
        add("label",nil,"Variable",3,1,8)
        add("label",nil,"Valor",11,1,6)
        add("label",nil,"Unidad o uso",17,1,7)
        for i=first,last do
            local item=items[i]
            local y=i-first+2
            add("label",nil,tostring(item.line),0,y,3)
            add("label",nil,excerpt(item.name,32),3,y,8).hint=item.name
            parameterInput(add,item,"p"..i,y,6)
        end
        local buttons={"Aceptar","Comprobar","Restablecer"}
        if first>1 then buttons[#buttons+1]="Anterior" end
        if last<#items then buttons[#buttons+1]="Siguiente" end
        buttons[#buttons+1]="Cancelar"
        local b,r=dialog(ui,buttons)
        if not b or b=="Cancelar" then return original end
        for i=first,last do items[i].value=r["p"..i] end
        if b=="Restablecer" then reset()
        elseif b=="Anterior" then first=first-8
        elseif b=="Siguiente" then first=first+8
        else
            while true do
                local ok,result=pcall(validate,b)
                if ok then
                    if result then return result end
                    break
                end
                if result==cancel then error(cancel,0) end
                local item
                first,item=parameterPage(items,tostring(result),first)
                if not correctParameter(item,b,tostring(result)) then break end
            end
        end
    end
end

local function expandEditor(ctx,original)
    local names={"Variables","Etiquetas","Salida"}
    local f=copy(original)
    local page=f[31]~="" and 1 or 2
    while true do
        local field=32-page
        local ui,add=panel()
        add("label",nil,names[page].." · "..excerpt(f[2],70),0,0,54)
        add("textbox","source",f[field],0,1,54,18)
        local buttons={"Aceptar","Comprobar"}
        if page==1 then buttons[#buttons+1]="Parámetros" end
        for i,title in ipairs(names) do if page~=i then buttons[#buttons+1]=title end end
        buttons[#buttons+1]="Cancelar"
        local b,r=dialog(ui,buttons)
        if not b or b=="Cancelar" then return original end
        f[field]=r.source
        if b=="Aceptar" then return f end
        if b=="Comprobar" then attempt(checkEffect,ctx,f)
        elseif b=="Parámetros" then f=attempt(editParameters,ctx,f) or f
        else page=find(names,b) end
    end
end

local function edit(ctx, original, libraryMode, draft, entry)
    local f=copy(draft or original)
    local adapted=entry and entry.fields and record(entry.fields)~=record(original)
    local title=phases[find(modes,f[1])].." · "..excerpt(f[2],80)
    if adapted then title=title.." · Fórmula adaptada. Exportar conserva la original." end
    while true do
        local ui,add=panel()
        local function field(k,kind,x,y,w,h,list,label)
            local value=f[k]
            if boolField[k] then value=value=="1" end
            if kind=="intedit" then value=tonumber(value) end
            add(kind,"v"..k,value,x,y,w,h,list,label)
        end
        add("label",nil,title,0,0,20)
        add("label",nil,"Plantilla",0,1,2)
        field(3,"dropdown",2,1,5,1,templates)
        field(32,"dropdown",7,1,4,1,languages)
        field(33,"checkbox",0,2,5,1,nil,"Modificar originales")
        field(4,"checkbox",5,2,3,1,nil,"Sin espacios")
        field(5,"checkbox",8,2,3,1,nil,"Vertical")
        for i,pair in ipairs({{"Inicio / Fin",12},{"Función X / Y",14},{"Dominio",16},
            {"Centro X / Y",18},{"Escala X / Y",20},{"Movimiento",24}}) do
            add("label",nil,pair[1],0,i+2,2)
            field(pair[2],"edit",2,i+2,4)
            field(pair[2]+1,"edit",6,i+2,5)
        end
        add("label",nil,"Tiempo",0,9,2)
        field(26,"edit",2,9,9)
        add("label",nil,"Alineación / Capa",0,10,3)
        field(22,"edit",3,10,2)
        field(23,"edit",5,10,2)
        add("label",nil,"Bucles",7,10,2)
        field(27,"edit",9,10,2)
        add("label",nil,"Tamaño",0,11,2)
        field(28,"edit",2,11,9)
        add("label",nil,"Conservar etiquetas",0,12,4)
        field(35,"dropdown",4,12,3,1,{"","Line","Word","Syl","Char"})
        field(34,"checkbox",7,12,4,1,nil,"Invertir")
        for i,label in ipairs({"Texto o dibujo de salida","Etiquetas ASS","Variables y funciones"}) do
            add("label",nil,label,11,1+(i-1)*3,9)
            field(i+28,"textbox",11,2+(i-1)*3,9,2)
        end
        for n,label in ipairs({"Color 1/3/4","Alfa 1/3/4"}) do
            add("label",nil,label,11,n+9,3)
            for j=0,2 do field(6+(n-1)*3+j,n==1 and "color" or "intedit",14+j*2,n+9,2) end
        end
        add("label",nil,"Estilo · "..ctx.plan.color_style,11,12,9)
        local first=libraryMode and "Guardar como" or "Usar cambios"
        local buttons={first,"Comprobar","Ampliar","Adaptar a plantilla","Colores del estilo","Restaurar base","Cancelar"}
        if not libraryMode then table.insert(buttons,2,"Guardar como") end
        local b,r=dialog(ui,buttons)
        if not b or b=="Cancelar" then return end
        for k=3,35 do
            local v=r["v"..k]
            if v~=nil then f[k]=boolField[k] and (v and "1" or "0") or tostring(v) end
        end
        if b=="Ampliar" then f=expandEditor(ctx,f)
        elseif b=="Restaurar base" then f=copy(original)
        elseif b=="Comprobar" then attempt(checkEffect,ctx,f)
        elseif b=="Adaptar a plantilla" then retarget(f)
        elseif b=="Colores del estilo" then
            local style=ctx.styles[ctx.plan.color_style]
            for j,c in ipairs({1,3,4}) do
                local color,alpha=rgb(style["color"..c])
                f[j+5],f[j+8]=color,tostring(alpha)
            end
        elseif attempt(checkSyntax,ctx,f) then return f,b end
    end
end

local function selectEffect(ctx,mode,name,variant,draft)
    local i=find(modes,mode)
    local list=choices(ctx,mode)
    local label=list.byId[id(mode,name,variant)] or list.byId[id(mode,name,1)] or list.byId[id(mode,defaultName,1)]
    local p=ctx.plan
    p.edit_phase=keys[i]
    p.phases[i]={use=true,label=label,draft=draft}
    p.flow=flows[4]
end

local function refresh(ctx)
    for i,state in ipairs(ctx.plan.phases) do
        local list=choices(ctx,modes[i])
        if not list.byName[state.label] then
            state.label=list.byId[id(modes[i],defaultName,1)]
        end
    end
end

local function removePersonal(db,entry,nextEffect)
    local mode,name=entry.mode,entry.name
    db.personal[id(mode,name)]=nil
    local prefix="phase."..keys[find(modes,mode)].."."
    local variant=tonumber(db.prefs[prefix.."variant"])
    if db.prefs[prefix.."choice"]==name and (not variant or variant==0) then
        if nextEffect and nextEffect[1]==mode then
            db.prefs[prefix.."choice"]=nextEffect[2]
            db.prefs[prefix.."variant"]="0"
            db.drafts[mode]=nil
        else
            db.prefs[prefix.."choice"]=defaultName
            db.prefs[prefix.."variant"]="1"
            db.prefs[prefix.."use"]="false"
            db.prefs.flow=flows[4]
            db.drafts[mode]=nil
        end
    end
end

local function discardDraft(ctx,mode,nextEffect)
    local phase=ctx.plan.phases[find(modes,mode)]
    return not phase.draft or nextEffect and record(phase.draft)==record(nextEffect)
        or notice("Se descartarán los cambios de "..phase.draft[2].." en la fase "..phases[find(modes,mode)]..".","Continuar")
end

local function putPersonal(db,f)
    local mode,name=f[1],f[2]
    local prefix="phase."..keys[find(modes,mode)].."."
    local k=id(mode,name)
    if db.personal[k] and db.prefs[prefix.."choice"]==name and (tonumber(db.prefs[prefix.."variant"]) or 0)==0 then
        db.drafts[mode]=nil
    end
    db.personal[k]=f
end

local function storeEffect(ctx,f,from,editing)
    local mode=f[1]
    local name=f[2]
    while true do
        local ui,add=panel()
        add("label",nil,"Biblioteca personal",0,0,9)
        add("label",nil,"Fase",0,1,2)
        add("dropdown","phase",phases[find(modes,mode)],2,1,7,1,phases)
        add("label",nil,"Nombre",0,2,2)
        add("edit","name",name,2,2,7)
        if from and from.fields then add("checkbox","move",false,0,3,9,1,nil,"Mover o renombrar el efecto personal de origen") end
        local b,r=dialog(ui,{"Guardar","Cancelar"})
        if b~="Guardar" then return end
        name,mode=r.name:gsub("_"," "):match("^%s*(.-)%s*$"),modes[find(phases,r.phase)]
        local new=copy(f)
        new[1],new[2]=mode,name
        local k=id(mode,name)
        if attempt(valid,new) and (not ctx.db.personal[k] or notice("Ya tienes una versión personal de "..name..".","Reemplazar")) then
            local moving=r.move and from and from.fields
            if not (editing and mode==f[1]) and not discardDraft(ctx,mode,f) then return end
            if moving and not editing and mode~=from.mode and not discardDraft(ctx,from.mode,f) then return end
            local db=copy(ctx.db)
            if moving then removePersonal(db,from,new) end
            putPersonal(db,new)
            if attempt(save,ctx,db) then
                refresh(ctx)
                selectEffect(ctx,mode,name,0)
                return true
            end
        end
    end
end

local function editPersonal(ctx,original,entry)
    local pending
    repeat
        pending=edit(ctx,original,true,pending,entry)
        if not pending then return end
    until storeEffect(ctx,pending,entry)
    return true
end

local function importFile(ctx)
    local ui,add=panel()
    add("label",nil,"Abre una biblioteca de Yuzu, un efecto o una copia de Effector AutoSave.",0,0,10)
    add("label",nil,"Duplicados",0,1,3)
    add("dropdown","policy","Renombrar",3,1,5,1,{"Renombrar","Omitir","Reemplazar personales"})
    local b,r=dialog(ui,{"Elegir archivo","Cancelar"})
    if b~="Elegir archivo" then return end
    local path=aegisub.dialog.open("Importar efectos",ctx.path.user,"","Efectos Lua (*.lua)|*.lua|Todos (*.*)|*.*",false,true)
    if not path then return end
    local candidates=legacy(check(read(path)))
    local db, count, serial=copy(ctx.db),0,{}
    for _,f in ipairs(candidates) do
        local m, name=f[1],f[2]
        local k=id(m,name)
        local clash=db.personal[k] or choices(ctx,m).byId[id(m,name,1)]
        if clash and r.policy=="Renombrar" then
            local n=serial[k] or 1
            repeat
                n=n+1
                f[2]=excerpt(name,496).." ("..n..")"
            until not db.personal[id(m,f[2])] and not choices(ctx,m).byId[id(m,f[2],1)]
            serial[k]=n
            k=id(m,f[2])
        end
        if not clash or r.policy~="Omitir" then
            if not db.personal[k] or record(db.personal[k])~=record(f) then
                putPersonal(db,valid(f))
                count=count+1
            end
        end
    end
    if count==0 then notice("No hay efectos nuevos.") return end
    if notice("Efectos para importar · "..count.."\nDuplicados · "..r.policy,"Importar") then
        local replaced={}
        for i,phase in ipairs(ctx.plan.phases) do
            local mode=modes[i]
            local active=choices(ctx,mode).byName[phase.label]
            if active and active.fields then
                local nextEffect=db.personal[id(mode,active.name)]
                if nextEffect and record(active.fields)~=record(nextEffect) then
                    if not discardDraft(ctx,mode,nextEffect) then return end
                    replaced[#replaced+1]=phase
                end
            end
        end
        save(ctx,db)
        for _,phase in ipairs(replaced) do phase.draft=nil end
        refresh(ctx)
    end
end

local function exportFile(ctx,entry)
    local options={"Solo personales","Catálogo completo"}
    if entry then table.insert(options,1,"Efecto elegido") end
    local b,r=dialog({{class="dropdown",items=options,value=options[1],name="scope",x=0,y=0,width=7,height=1}},
        {"Exportar","Cancelar"})
    if b~="Exportar" then return end
    local lines = {}
    if r.scope=="Efecto elegido" then lines[#lines+1]=serialize(definition(entry))
    else
        local stream=check(io.open(cache.path,"rb"))
        local ok,why=pcall(function()
            for _,m in ipairs(modes) do
                for i,e in ipairs(choices(ctx,m).entries) do
                    if i%100==0 then progress("Exportando efectos") end
                    if e.fields or r.scope=="Catálogo completo" then
                        lines[#lines+1]=serialize(definition(e,stream))
                    end
                end
            end
        end)
        stream:close()
        check(ok,why)
    end
    check(#lines>0, "No hay efectos para exportar.")
    local path=aegisub.dialog.save("Exportar efectos",ctx.path.user,"KE-K-effects.lua","Efectos Lua (*.lua)|*.lua",true)
    if path then
        check(path:lower():match("%.lua$") and not path:lower():match("[/\\]kara%-effector%-keres%.lua$"),
            "Elige un archivo de efectos .lua diferente del macro.")
        replace(path,table.concat(lines,"\n").."\n",read(path),true)
    end
end

local function history(ctx)
    local labels={}
    for n,set in ipairs(ctx.db.history) do
        labels[n]=n.." · "..set.date.." · "..#set.effects..(#set.effects==1 and " fase · " or " fases · ")..set.effects[1][2]
    end
    if #labels==0 then notice("El historial está vacío.") return end
    local ui,add=panel()
    add("label",nil,"Recupera los efectos y sus colores como borrador. Los subtítulos se conservan.",0,0,10)
    add("dropdown","snapshot",labels[1],0,1,10,1,labels)
    local b,r=dialog(ui,{"Recuperar","Vaciar","Cancelar"})
    if b=="Vaciar" and notice("Se borrará el historial de aplicaciones.","Vaciar") then
        save(ctx,{prefs=ctx.db.prefs,personal=ctx.db.personal,history={},drafts=ctx.db.drafts})
    elseif b=="Recuperar" then
        local snapshot=ctx.db.history[find(labels,r.snapshot)]
        local nextByMode={}
        for _,f in ipairs(snapshot.effects) do nextByMode[f[1]]=restoreFormula(f) end
        for _,m in ipairs(modes) do
            if not discardDraft(ctx,m,nextByMode[m]) then return end
        end
        for _,s in ipairs(ctx.plan.phases) do s.use,s.draft=false,nil end
        local opts=snapshot.options or {}
        local restored=newPlan(ctx,opts)
        for k in pairs(defaults) do
            if opts[k] and (k:match("^color_") or k:match("^alpha_") or k:match("^opt") or k=="tags_filter") then
                ctx.plan[k]=restored[k]
            end
        end
        local seed=tonumber(opts.seed)
        if seed and seed>=0 and seed<=2147483647 then ctx.plan.seed=math.floor(seed) end
        for _,f in ipairs(snapshot.effects) do
            selectEffect(ctx,f[1],f[2],tonumber(opts[f[1]]) or 0,nextByMode[f[1]])
        end
        return true
    end
end

local function backups(ctx)
    local actions={"Guardar copia","Abrir copia"}
    if exists(ctx.path.db..".bak") then actions[#actions+1]="Recuperar anterior" end
    actions[#actions+1]="Volver"
    local ui,add=panel()
    add("label",nil,"Biblioteca, preferencias, borradores e historial guardados",0,0,11)
    add("edit","path",ctx.path.db,0,1,11)
    local action=dialog(ui,actions)
    local filter="Copias de Keres (*.kek)|*.kek|Todos (*.*)|*.*"
    if action=="Guardar copia" then
        local path=aegisub.dialog.save("Guardar copia",ctx.path.user,"Keres-"..os.date("%Y-%m-%d")..".kek",filter,true)
        if not path then return end
        check(path:lower():match("%.kek$"),"Elige un archivo con la extensión .kek.")
        replace(path,dump(ctx.db),read(path),true)
        return
    end
    local path
    if action=="Recuperar anterior" then path=ctx.path.db..".bak"
    elseif action=="Abrir copia" then path=aegisub.dialog.open("Recuperar copia",ctx.path.user,"",filter,false,true) end
    if not path then return end
    local db=database(check(read(path)))
    local n=0
    for _ in pairs(db.personal) do n=n+1 end
    if not notice(("La copia sustituirá los datos actuales y los cambios sin guardar.\nEfectos personales · %d\nAplicaciones en el historial · %d"):format(n,#db.history),"Recuperar") then return end
    local blocked=ctx.blocked
    ctx.blocked=false
    local ok,why=pcall(save,ctx,db)
    if not ok then ctx.blocked=blocked error(why,0) end
    ctx.plan=newPlan(ctx,ctx.db.prefs)
    return true
end

local function licenses()
    local file=check(io.open(cache.path,"rb"))
    local n=cache.noticeSize
    local text=file:seek("set",cache.size-n) and file:read(n)
    file:close()
    check(text and #text==n and adler(text)==cache.noticeHash,
        "No se pudo leer la licencia. Vuelve a extraer effects.kfx.")
    dialog({
        {class="label",label="Kara Effector Keres · "..script_version,x=0,y=0,width=50,height=1},
        {class="textbox",name="licenses",text=text,x=0,y=1,width=50,height=18}
    },{"Cerrar"})
end

local function tools(ctx,entry)
    local buttons={"Importar","Exportar","Historial","Copias"}
    if cache.noticeSize>0 then buttons[#buttons+1]="Licencias" end
    if entry and entry.fields then table.insert(buttons,"Eliminar personal") end
    buttons[#buttons+1]="Volver"
    local b=dialog({{class="label",label=entry and entry.name or "Biblioteca",x=0,y=0,width=8,height=1}},buttons)
    if b=="Licencias" then licenses()
    elseif b=="Importar" then importFile(ctx)
    elseif b=="Exportar" then exportFile(ctx,entry)
    elseif b=="Historial" then return history(ctx)
    elseif b=="Copias" then return backups(ctx)
    elseif b=="Eliminar personal" and notice("Eliminar de la biblioteca personal\n"..entry.name,"Eliminar") then
        local current=ctx.plan.phases[find(modes,entry.mode)]
        if choices(ctx,entry.mode).byName[current.label]==entry and not discardDraft(ctx,entry.mode) then return end
        local db=copy(ctx.db)
        removePersonal(db,entry)
        save(ctx,db)
        refresh(ctx)
    end
end

local accents={}
for replacement,letters in pairs({a="ÁáÀàÄäÂâÃã",e="ÉéÈèËëÊê",i="ÍíÌìÏïÎî",
    o="ÓóÒòÖöÔôÕõ",u="ÚúÙùÜüÛû",n="Ññ"}) do
    for letter in letters:gmatch("\195[\128-\191]") do accents[letter]=replacement end
end

local function searchKey(text)
    return (text:lower():gsub("\195[\128-\191]",accents))
end

local function library(ctx)
    local origins={"Todos","Keres","Yuzu","Personales"}
    local mode=find(keys,ctx.plan.edit_phase)
    local origin,search,page="Todos","",nil
    while true do
        local m=modes[mode]
        local list=choices(ctx,m)
        local matches, personal={},0
        local key=searchKey(search)
        local current=ctx.plan.phases[mode].label
        for _ in pairs(ctx.db.personal) do personal=personal+1 end
        for i,e in ipairs(list.entries) do
            local group=e.fields and "Personales" or (e.name:match("^Keres · ") and "Keres" or "Yuzu")
            if (origin=="Todos" or origin==group) and (key=="" or searchKey(e.name):find(key,1,true)) then
                matches[#matches+1]=list.labels[i]
                if not page and current==list.labels[i] then page=math.ceil(#matches/50) end
            end
        end
        local count=math.max(1,math.ceil(#matches/50))
        page=math.max(1,math.min(page or 1,count))
        local first=(page-1)*50+1
        local items={}
        for i=first,math.min(#matches,first+49) do items[#items+1]=matches[i] end
        if #items==0 then items={"Sin coincidencias"} end
        local ui, add=panel()
        add("label",nil,("Biblioteca · %d incluidos · %d %s"):format(cache.count,personal,personal==1 and "personal" or "personales"),0,0,11)
        add("label",nil,"Fase",0,1,2)
        add("dropdown","phase",phases[mode],2,1,4,1,phases)
        add("dropdown","origin",origin,6,1,5,1,origins)
        add("label",nil,"Buscar",0,2,2)
        add("edit","query",search,2,2,31)
        add("label",nil,"Página",0,3,2)
        local c=add("intedit","page",page,2,3,2)
        c.min,c.max=1,count
        add("label",nil,"de "..count.." · "..#matches..(#matches==1 and " coincidencia" or " coincidencias"),4,3,7)
        add("label",nil,"Efecto",0,4,2)
        add("dropdown","effect",find(items,current) and current or items[1],2,4,31,1,items)
        local b,r=dialog(ui,{"Buscar","Anterior","Siguiente","Usar","Editar","Nuevo","Más","Cerrar"})
        if not b or b=="Cerrar" then return end
        local changed=r.origin~=origin or r.query~=search or r.phase~=phases[mode]
        origin,search,mode=r.origin,r.query,find(phases,r.phase)
        page=changed and 1 or r.page
        local e=not changed and #matches>0 and list.byName[r.effect] or nil
        if b=="Nuevo" then
            local catalog=choices(ctx,modes[mode])
            local f=materialize(catalog.byName[catalog.byId[id(modes[mode],defaultName,1)]])
            f[2]="Nuevo efecto"
            if editPersonal(ctx,f) then return end
        elseif b=="Más" then
            if attempt(tools,ctx,e) then return end
        elseif not changed and b=="Anterior" then page=page-1
        elseif not changed and b=="Siguiente" then page=page+1
        elseif e and b=="Usar" then
            if discardDraft(ctx,m) then selectEffect(ctx,m,e.name,e.variant) return end
        elseif e and b=="Editar" then
            if editPersonal(ctx,materialize(e),e) then return end
        end
    end
end

local function assistant(ctx)
    local p=ctx.plan
    local ui, add=panel()
    add("label",nil,ctx.resumed and "Kara Effector Keres · Última prueba" or "Kara Effector Keres · Asistente por fases",0,0,9)
    add("label",nil,"Selección · "..#ctx.selection,9,0,5)
    add("label",nil,"Destino",0,1,2)
    add("dropdown","line_style",p.line_style,2,1,5,1,ctx.targets)
    add("label",nil,"Flujo",7,1,1)
    add("dropdown","flow",p.flow,8,1,6,1,flows).hint="Elige un flujo y pulsa Cargar flujo para revisar sus fases."
    add("label",nil,"Fase",0,2,2)
    add("label",nil,"Usar",2,2,1)
    add("label",nil,"Efecto",3,2,9)
    add("label",nil,"Origen",12,2,2)
    for i,phase in ipairs(p.phases) do
        add("label",nil,phases[i],0,i+2,2)
        add("checkbox","use"..i,phase.use,2,i+2,1,1,nil,"")
        local list=choices(ctx,modes[i])
        local entry=list.byName[phase.label]
        local origin=phase.draft and "Borrador" or entry.fields and "Personal" or entry.name:match("^Keres · ") and "Keres" or "Yuzu"
        add("dropdown","fx"..i,phase.label,3,i+2,9,1,list.labels)
        add("label",nil,origin,12,i+2,2).hint=phase.draft and phase.draft[2] or entry.name
    end
    add("label",nil,"Fase a editar",0,9,2)
    add("dropdown","phase",phases[find(keys,p.edit_phase)],2,9,5,1,phases)
    add("label",nil,"Estilo",7,9,1)
    add("dropdown","color_style",p.color_style,8,9,6,1,ctx.names)
    add("label",nil,"Color 1/2/3/4",0,10,2)
    add("label",nil,"Alfa 1/2/3/4",0,11,2)
    for i=1,4 do
        local color,alpha="color_"..i.."c","alpha_"..i.."a"
        add("color",color,p[color],3*i-1,10,3)
        add("intedit",alpha,p[alpha],3*i-1,11,3)
    end
    local b,r=dialog(ui,{"Aplicar","Probar 1 línea","Cargar flujo","Editar fase","Parámetros","Biblioteca","Colores","Opciones","Cancelar"})
    if not b or b=="Cancelar" then return end
    local flow=find(flows,r.flow)
    local reload=(r.flow~=p.flow or b=="Cargar flujo") and flow~=4
    local preset=reload and flow>4
    local nextPhases,changed,discard={},false,false
    for i,phase in ipairs(p.phases) do
        local label,use=r["fx"..i],r["use"..i]
        if preset and i<=4 then
            label=check(choices(ctx,modes[i]).byId[id(modes[i],r.flow,1)],"Actualiza effects.kfx para usar este flujo.")
        end
        if reload then use=i<=(({3,4,6})[flow] or 4) end
        local draft=phase.draft
        if label~=phase.label or preset and i<=4 then
            discard=discard or draft~=nil
            draft=nil
        end
        if phase.use~=use or (label~=phase.label and flow>4) then changed=true end
        nextPhases[i]={label=label,use=use,draft=draft}
    end
    if discard and not notice("El cambio de efecto descartará las ediciones de esa fase.","Continuar") then
        return "Cargar flujo"
    end
    p.phases=nextPhases
    if not reload and changed then r.flow=flows[4] end
    p.edit_phase=keys[find(phases,r.phase)]
    for k in pairs(defaults) do if r[k]~=nil then p[k]=r[k] end end
    return b
end

local function editPhase(ctx,parameters)
    local p=ctx.plan
    local i=find(keys,p.edit_phase)
    local state=p.phases[i]
    local entry=choices(ctx,modes[i]).byName[state.label]
    local original=materialize(entry)
    local pending=state.draft or original
    while true do
        local f,action
        if parameters then
            f=editParameters(ctx,pending)
            if f[31]==pending[31] then return end
            action="Usar cambios"
        else
            f,action=edit(ctx,original,false,pending,entry)
            if not f then return end
        end
        if action=="Usar cambios" then
            state.draft=record(f)~=record(original) and f or nil
            state.use=true
            p.flow=flows[4]
            return
        end
        if storeEffect(ctx,f,entry,true) then return end
        pending=f
    end
end

local function macro(subs,selection)
    local ctx=inspect(subs, selection)
    ctx.plan=newPlan(ctx,ctx.db.prefs)
    resume(ctx,subs)
    while true do
        local b=assistant(ctx)
        if not b then return end
        local p=ctx.plan
        if b=="Opciones" then attempt(options,ctx)
        elseif b=="Colores" then
            for i=1,4 do
                p["color_"..i.."c"],p["alpha_"..i.."a"]=rgb(ctx.styles[p.color_style]["color"..i])
            end
        elseif b=="Biblioteca" then attempt(library,ctx)
        elseif b=="Editar fase" or b=="Parámetros" then attempt(editPhase,ctx,b=="Parámetros")
        elseif b~="Cargar flujo" then
            local applied=attempt(generate,ctx,subs,b=="Probar 1 línea")
            if applied then return applied, applied[1] end
        end
    end
end

aegisub.register_macro(script_name,script_description,function(subs,sel)
    local ok, result, active=pcall(macro,subs,sel)
    if not ok then
        if result~=cancel then notice(result) end
        aegisub.cancel()
        return
    end
    if result then return result,active end
end)
