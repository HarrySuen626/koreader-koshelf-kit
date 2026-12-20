local Container=require("ui/widget/container/inputcontainer")
local UIManager=require("ui/uimanager")
local DS=require("datastorage")
local Export=require("readingstatsrelay_export")
local R=Container:extend{name="readingstatsrelay"}
function R:runExport()
    if os.time()-(self.last_try or 0)<15 then return end
    self.last_try=os.time()
    pcall(Export.export,DS:getSettingsDir(),self.device)
end
function R:init()
    self.device=require("readingstatsrelay_device")
    self.timer=function()
        self:runExport()
        UIManager:scheduleIn(180,self.timer)
    end
    self.soon=function() self:runExport() end
    UIManager:scheduleIn(3,self.timer)
end
function R:onResume()
    UIManager:unschedule(self.soon)
    UIManager:scheduleIn(6,self.soon)
end
R.onFlushSettings=R.onResume
function R:onCloseWidget()
    if self.timer then UIManager:unschedule(self.timer) end
    if self.soon then UIManager:unschedule(self.soon) end
    self:runExport()
end
return R
