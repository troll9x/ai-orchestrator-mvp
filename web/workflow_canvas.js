'use strict';

(() => {
  const viewport = document.querySelector('#graph');
  const world = viewport.querySelector('.workflow-world');
  const canvas = world.querySelector('canvas');
  const nodes = world.querySelector('.workflow-nodes');
  const glow = world.querySelector('.workflow-glow');
  const ctx = canvas.getContext('2d');
  const positions = new Map();
  const nodeWidth = 154, nodeHeight = 64;
  let model = {nodes:[], links:[], size:[1080,440]};
  let camera = {x:0,y:0,zoom:1};
  let drag, fitted = false, layoutId = '', signature = '';

  function connection(fromId,toId) {
    const from = positions.get(fromId), to = positions.get(toId);
    if (!from || !to) return null;
    const back = from.x >= to.x;
    const same = Math.abs(from.x - to.x) < 40;
    const startX = back && !same ? from.x : from.x + nodeWidth;
    const endX = back || same ? to.x + nodeWidth : to.x;
    const startY = from.y + nodeHeight / 2;
    const endY = to.y + nodeHeight / 2;
    const span = Math.max(25, Math.abs(endX - startX) * .45);
    const first = startX + (back && !same ? -1 : 1) * span;
    const second = endX + (same || back ? span : -span);
    const curve = new Path2D(`M${startX},${startY} C${first},${startY} ${second},${endY} ${endX},${endY}`);
    return {curve,startX,startY,endX,endY,first,second};
  }

  function lightConnection(from,to) {
    const line = connection(from,to);
    if (!line) return;
    const [width,height] = model.size;
    const trace = document.createElement('canvas');
    trace.className = 'edge-trace';
    trace.dataset.from = from;
    trace.dataset.to = to;
    trace.width = width; trace.height = height;
    const pen = trace.getContext('2d');
    pen.lineWidth = 3.5;
    pen.strokeStyle = '#ffb981';
    pen.stroke(line.curve);
    const spark = document.createElement('span');
    spark.className = 'edge-spark';
    spark.style.offsetPath = `path("M${line.startX},${line.startY} C${line.first},${line.startY} ${line.second},${line.endY} ${line.endX},${line.endY}")`;
    glow.append(trace,spark);
    trace.addEventListener('animationend',()=>trace.remove(),{once:true});
    spark.addEventListener('animationend',()=>spark.remove(),{once:true});
    setTimeout(()=>{trace.remove();spark.remove();},1700);
  }

  function paintCamera() {
    world.style.transform = `translate(${camera.x}px, ${camera.y}px) scale(${camera.zoom})`;
    document.querySelector('#zoom-level').textContent = `${Math.round(camera.zoom * 100)}%`;
  }

  function fit() {
    const [width,height] = model.size;
    const zoom = Math.max(.32, Math.min(1.15,(viewport.clientWidth - 22) / width,(viewport.clientHeight - 20) / height));
    camera = {x:Math.max(10, (viewport.clientWidth - width * zoom) / 2),
              y:Math.max(10, (viewport.clientHeight - height * zoom) / 2), zoom};
    fitted = true;
    paintCamera();
  }

  function zoom(factor, x = viewport.clientWidth / 2, y = viewport.clientHeight / 2) {
    const value = Math.min(1.7,Math.max(.3,camera.zoom * factor));
    const ratio = value / camera.zoom;
    camera = {zoom:value,x:x - (x-camera.x)*ratio,y:y - (y-camera.y)*ratio};
    paintCamera();
  }

  function drawLinks() {
    const [width,height] = model.size;
    const resolution = Math.min(devicePixelRatio || 1,2);
    if (canvas.width !== width * resolution || canvas.height !== height * resolution) {
      canvas.width = width * resolution;
      canvas.height = height * resolution;
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
    }
    ctx.setTransform(resolution,0,0,resolution,0,0);
    ctx.clearRect(0,0,width,height);
    for (const edge of model.links) {
      const line = connection(edge.from,edge.to);
      if (!line) continue;
      const {curve,endX,endY,second} = line;
      ctx.strokeStyle = edge.active ? '#ffaf82' : edge.observed ? '#879de0' : '#596985';
      ctx.lineWidth = edge.active ? 3.2 : edge.observed ? 1.75 : 1.2;
      ctx.setLineDash(edge.observed ? [] : [4,4]);
      ctx.stroke(curve);
      ctx.setLineDash([]);
      ctx.fillStyle = ctx.strokeStyle;
      ctx.beginPath();
      ctx.moveTo(endX,endY);
      const away = second < endX ? -1 : 1;
      ctx.lineTo(endX+away*7,endY-3.5);
      ctx.lineTo(endX+away*7,endY+3.5);
      ctx.closePath();
      ctx.fill();
    }
  }

  function place(node) {
    const point = positions.get(node.dataset.node);
    node.style.left = `${point.x}px`;
    node.style.top = `${point.y}px`;
  }

  function render(next) {
    model = next;
    if (layoutId !== next.layout) {
      positions.clear(); glow.replaceChildren(); signature = ''; fitted = false; layoutId = next.layout;
    }
    for (const item of model.nodes) if (!positions.has(item.id)) positions.set(item.id,{x:item.x,y:item.y});
    const current = JSON.stringify(model.nodes);
    if (signature !== current && !drag) {
      nodes.replaceChildren(...model.nodes.map(item => {
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.node = item.id;
        button.className = `workflow-node ${item.selected ? 'selected' : ''} ${item.active ? 'active' : ''}`;
        button.setAttribute('aria-pressed',String(Boolean(item.selected)));
        const title = document.createElement('strong');
        title.textContent = item.label;
        const subtitle = document.createElement('span');
        subtitle.textContent = item.subtitle;
        button.append(title,subtitle);
        button.addEventListener('click', () => { if (!drag?.moved) model.select(item.id); });
        place(button);
        return button;
      }));
      signature = current;
    }
    drawLinks();
    if (!fitted) fit();
  }

  viewport.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    const node = event.target.closest('.workflow-node');
    drag = {node,id:event.pointerId,startX:event.clientX,startY:event.clientY,origin:node ? {...positions.get(node.dataset.node)} : {...camera},moved:false};
    if (!node) viewport.setPointerCapture(event.pointerId);
  });
  viewport.addEventListener('pointermove', event => {
    if (!drag || drag.id !== event.pointerId) return;
    const dx = event.clientX - drag.startX, dy = event.clientY - drag.startY;
    if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = true;
    if (!drag.moved) return;
    if (drag.node) {
      viewport.setPointerCapture(event.pointerId);
      positions.set(drag.node.dataset.node,{
        x:Math.min(model.size[0]-nodeWidth-4,Math.max(4,drag.origin.x+dx/camera.zoom)),
        y:Math.min(model.size[1]-nodeHeight-4,Math.max(4,drag.origin.y+dy/camera.zoom))});
      place(drag.node); drawLinks();
    } else {
      camera.x = drag.origin.x+dx; camera.y = drag.origin.y+dy; paintCamera();
    }
  });
  const release = event => { if (drag?.id === event.pointerId) setTimeout(() => { drag = null; },0); };
  viewport.addEventListener('pointerup',release);
  viewport.addEventListener('pointercancel',release);
  viewport.addEventListener('wheel',event => {
    if (!event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    const box = viewport.getBoundingClientRect();
    zoom(event.deltaY > 0 ? .9 : 1.11,event.clientX-box.left,event.clientY-box.top);
  },{passive:false});
  document.querySelectorAll('[data-zoom]').forEach(button => button.addEventListener('click',() => {
    if (button.dataset.zoom === 'fit') fit();
    else zoom(button.dataset.zoom === 'in' ? 1.2 : 1/1.2);
  }));
  new ResizeObserver(fit).observe(viewport);
  window.WorkflowCanvas = {render, lightConnection};
})();
