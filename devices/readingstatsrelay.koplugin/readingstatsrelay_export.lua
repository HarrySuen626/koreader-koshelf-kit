local SQ3 = require("lua-ljsqlite3/init")
local M = {}
local SQL = [[
SELECT lower(b.md5),p.start_time,max(p.duration)
FROM book b JOIN page_stat_data p ON p.id_book=b.id
WHERE length(b.md5)=32 AND p.start_time>=946684800 AND p.duration>0
GROUP BY lower(b.md5),p.start_time ORDER BY 1,2 LIMIT 200001
]]
function M.export(root, device)
    if type(device)~="string" or #device>32 or not device:match("^[a-z][a-z0-9%-]*$") then return false end
    local dir=root.."/syncery/synceryhash"
    local p=dir.."/reading-stats-"..device.."-v1.tsv"
    local conn=SQ3.open(root.."/statistics.sqlite3","ro")
    local ok, cols=pcall(conn.exec,conn,SQL)
    pcall(conn.close,conn)
    if not ok or type(cols)~="table" or type(cols[1])~="table" or #cols[1]==0 or #cols[1]>200000 then return false end
    local parts={"koreader-reading-times-v1\t"..device.."\n"}
    local ceiling=os.time()+600
    for i, hash in ipairs(cols[1]) do
        local start, dur=tonumber(cols[2][i]),tonumber(cols[3][i])
        if type(hash)=="string" and #hash==32 and hash:match("^[a-f0-9]+$")
            and start and dur and start<=ceiling and dur>0 and dur<=86400 then
            parts[#parts+1]=string.format("%s\t%d\t%d\n",hash,start,dur)
        end
    end
    if #parts<2 then return false end
    local bytes=table.concat(parts)
    local old=io.open(p,"rb")
    if old then local equal=old:read(#bytes+1)==bytes; old:close(); if equal then return true end end
    local tmp=p..".new"
    local f=io.open(tmp,"wb")
    if not f then return false end
    local written=f:write(bytes)
    local closed=f:close()
    if written and closed and os.rename(tmp,p) then return true end
    os.remove(tmp)
    return false
end
return M
