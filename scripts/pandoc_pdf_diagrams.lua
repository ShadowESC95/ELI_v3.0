-- The documents' Mermaid diagrams drawn for the PDFs with Graphviz, here and with nothing sent anywhere. GitHub draws
-- the same sources itself. Reads what the documents use: flowcharts (shapes, labelled and dotted arrows, groups) and a
-- mind map. Without Graphviz the diagram stays as its text, and the build says so.

local WIDE, TALL = 6.6, 8.2   -- inches a page of pdf_look.sh has for it

local SHAPES = {              -- opening, closing, how Graphviz draws it; the longer openings first
  {"([", "])", 'shape=box style="rounded,filled" fillcolor="#dbeafe"'},
  {"[(", ")]", 'shape=cylinder style=filled fillcolor="#ecfdf5"'},
  {"[[", "]]", 'shape=box peripheries=2 style=filled fillcolor="#ecfdf5"'},
  {"((", "))", 'shape=ellipse style=filled fillcolor="#dbeafe"'},
  {"[/", "/]", 'shape=parallelogram style=filled fillcolor="#f8fafc"'},
  {"{", "}", 'shape=box style="filled,diagonals" fillcolor="#fef9c3"'},
  {"[", "]", 'shape=box style=filled fillcolor="#f8fafc"'},
}

local function words(s)
  s = s:gsub('^"(.*)"$', "%1"):gsub("\\", "\\\\"):gsub('"', '\\"'):gsub("<br%s*/?>", "\\n")
  return '"' .. s .. '"'
end

local function flowchart(text)
  local nodes, order, edges, groups, inside = {}, {}, {}, {}, {}
  local rest

  local function node()
    local id = rest:match("^%s*([%w_]+)")
    if not id then return nil end
    rest = rest:gsub("^%s*[%w_]+", "", 1)
    if not nodes[id] and not groups[id] then
      nodes[id] = {label = id, look = SHAPES[#SHAPES][3], group = inside[#inside]}
      order[#order + 1] = id
    end
    for _, s in ipairs(SHAPES) do
      if rest:sub(1, #s[1]) == s[1] then
        local stop = rest:find(s[2], #s[1] + 1, true)
        if stop then
          nodes[id].label, nodes[id].look = rest:sub(#s[1] + 1, stop - 1), s[3]
          rest = rest:sub(stop + #s[2])
        end
        break
      end
    end
    return id
  end

  for line in text:gmatch("[^\n]+") do
    line = line:gsub("^%s+", ""):gsub("%s+$", "")
    local group, title = line:match("^subgraph%s+([%w_]+)%s*%[?(.-)%]?$")
    if group then
      groups[group] = {title = title ~= "" and title or group, first = nil}
      inside[#inside + 1] = group
    elseif line == "end" then
      inside[#inside] = nil
    elseif not line:match("^flowchart") and not line:match("^direction") and line ~= "" then
      rest = line
      local from = node()
      while from do
        local dotted = rest:match("^%s*%-%.%->") ~= nil
        local after = rest:match("^%s*%-%.%->(.*)$") or rest:match("^%s*%-%->(.*)$")
        if not after then break end
        rest = after
        local said = rest:match("^|([^|]*)|")
        if said then rest = rest:sub(#said + 3) end
        local to = node()
        if not to then break end
        edges[#edges + 1] = {from, to, said, dotted}
        from = to
      end
      if rest:match("%S") then return nil, "not read: " .. line end
    end
  end

  local out = {}
  for _, id in ipairs(order) do
    local n = nodes[id]
    if n.group then
      local g = groups[n.group]
      g.first = g.first or id
      g[#g + 1] = id
    end
    out[#out + 1] = string.format("%s [label=%s %s];", id, words(n.label), n.look)
  end
  local joined = {}
  for _, e in ipairs(edges) do joined[e[1]], joined[e[2]] = true, true end
  for id, g in pairs(groups) do
    local loose = {}   -- what no arrow places is put under one another, not side by side off the page
    for _, n in ipairs(g) do if not joined[n] then loose[#loose + 1] = n end end
    if #loose > 1 then out[#out + 1] = table.concat(loose, " -> ") .. " [style=invis];" end
    if groups[id] and joined[id] and #loose > 0 then g.last = loose[#loose] end
    out[#out + 1] = string.format('subgraph cluster_%s { label=%s; color="#94a3b8"; %s; }', id, words(g.title), table.concat(g, "; "))
  end
  for _, e in ipairs(edges) do
    local look = {}
    if groups[e[1]] then look[#look + 1] = "ltail=cluster_" .. e[1]; e[1] = groups[e[1]].last or groups[e[1]].first end
    if groups[e[2]] then look[#look + 1] = "lhead=cluster_" .. e[2]; e[2] = groups[e[2]].first end
    if e[3] then look[#look + 1] = "label=" .. words(e[3]) end
    if e[4] then look[#look + 1] = "style=dashed" end
    out[#out + 1] = string.format("%s -> %s [%s];", e[1], e[2], table.concat(look, " "))
  end
  return table.concat(out, "\n")
end

local function mindmap(text)
  local out, above, n = {}, {}, 0
  for line in text:gmatch("[^\n]+") do
    local indent, said = line:match("^(%s*)(.-)%s*$")
    if said ~= "" and said ~= "mindmap" then
      said = said:match("^[%w_]*%(%((.*)%)%)$") or said
      n = n + 1
      while #above > 0 and above[#above][1] >= #indent do above[#above] = nil end
      out[#out + 1] = string.format('n%d [label=%s %s];', n, words(said), SHAPES[#above == 0 and 4 or #above == 1 and 1 or 7][3])
      if #above > 0 then out[#out + 1] = string.format("n%d -> n%d [arrowhead=none];", above[#above][2], n) end
      above[#above + 1] = {#indent, n}
    end
  end
  return table.concat(out, "\n")
end

local function dot(body, way, format)
  if way == "LR" then body = body:gsub("[^\n]* %[style=invis%];", "") end   -- across, they stand under one another anyway
  return pandoc.pipe("dot", {"-T" .. format}, string.format([[digraph { compound=true; rankdir=%s; nodesep=0.25; ranksep=0.4;
    node [fontname="DejaVu Sans" fontsize=11 margin="0.14,0.08" color="#475569"];
    edge [fontname="DejaVu Sans" fontsize=10 color="#475569"]; graph [fontname="DejaVu Sans" fontsize=11];
    %s }]], way, body))
end

-- How large the diagram can be: laid down or across the page, upright or turned on its side.
local function best(body)
  local found
  for _, way in ipairs({"TB", "LR"}) do
    local w, h = dot(body, way, "plain"):match("^graph %S+ (%S+) (%S+)")
    w, h = tonumber(w), tonumber(h)
    local upright, turned = math.min(1, WIDE / w, TALL / h), math.min(1, TALL / w, WIDE / h)
    if not found or upright > found.size then found = {way = way, size = upright, wide = w, angle = nil} end
    if upright < 0.6 and turned > 1.25 * found.size then found = {way = way, size = turned, wide = w, angle = "90"} end
  end
  return found
end

local drawn = 0

function CodeBlock(el)
  if not el.classes:includes("mermaid") then return nil end
  local body, why
  if el.text:match("^%s*mindmap") then body = mindmap(el.text) else body, why = flowchart(el.text) end
  if not body then error("a diagram is " .. why) end
  local ok, page = pcall(best, body)
  if not ok then
    io.stderr:write("[WARN] Graphviz is not here: a diagram is printed as its text\n")
    return nil
  end
  drawn = drawn + 1
  local name = "diagram-" .. drawn .. ".pdf"
  pandoc.mediabag.insert(name, "application/pdf", dot(body, page.way, "pdf"))
  local width = string.format("%.2fin", page.wide * page.size)
  if page.angle then
    return pandoc.RawBlock("latex", "\\begin{center}\\rotatebox{90}{\\includegraphics[width=" .. width .. "]{" .. name .. "}}\\end{center}")
  end
  return pandoc.Para({pandoc.Image({}, name, "", {width = width})})
end
