// A single layout in printer's points for both downloadable formats.
const ChartExport = (() => {
  'use strict';
  const font = __FONT__;
  const width = 504, dpi = 600, ink = '#172f39', muted = '#405563';
  const fmt = n => n.toLocaleString('en-US');
  const bytes = s => Uint8Array.from(atob(s), ch => ch.charCodeAt(0));
  const glyph = ch => font.glyphs[ch] ?? 0;
  const measure = (s, size) => Array.from(s).reduce((w,ch) => w + font.widths[glyph(ch)],0)*size/1000;

  function layout(chart) {
    const ops = [];
    function text(s,x,y,size=9,align='left',color=ink,angle=0) {
      const offset = measure(s,size)*({left:0,center:0.5,right:1}[align]);
      ops.push({type:'text',s,x:x-offset*Math.cos(angle),y:y-offset*Math.sin(angle),size,color,angle});
    }
    function rect(x,y,w,h,color) {ops.push({type:'rect',x,y,w,h,color})}
    function line(x,y,x2,y2,w,color) {ops.push({type:'line',x,y,x2,y2,w,color})}
    function wrap(s,limit,size) {
      const lines = [];
      let part = '';
      for(const ch of s) {
        if(measure(part+ch,size)>limit){
          const split = part.lastIndexOf(' ')+1 || part.length;
          lines.push(part.slice(0,split).trim());
          part = part.slice(split);
        }
        part += ch;
      }
      return [...lines,part.trim()];
    }
    text(chart.title,12,18,12);
    text(chart.subtitle,12,32,8.5,'left',muted);
    let top = 45;
    if(chart.kind==='histogram') {
      const max = Math.max(...chart.rows.map(r=>r.total),1);
      const left = Math.min(195,Math.max(...chart.rows.map(r=>measure(r.name,9)))+20);
      const span = width-left-measure(fmt(max),9)-20;
      for(const r of chart.rows) {
        const lines = wrap(r.name,left-18,9), y = top+(lines.length-1)*5+6;
        lines.forEach((s,j)=>text(s,left-7,top+9+j*10,9,'right'));
        const length = span*r.total/max;
        rect(left,y-4.5,length,9,'#2869a4');
        text(fmt(r.total),left+length+5,y+3);
        top += lines.length*10+6;
      }
      return {ops,height:top+6};
    }
    if(chart.legend) {
      let x=12;
      for(const {label,color} of chart.legend) {
        const span=measure(label,8)+22;
        if(x+span>width){x=12;top+=13}
        rect(x,top-6,7,7,color);
        text(label,x+10,top,8);
        x+=span;
      }
      top+=18;
    }
    const trend=chart.kind==='trend', rows=chart.rows;
    const peak=Math.max(1,...rows.map(r=>r.total));
    const step=Math.ceil(peak/4), ticks=Math.ceil(peak/step), max=step*ticks;
    const left=24+measure(fmt(max),8), right=width-(trend?47:12);
    const bottom=top+172, y=v=>bottom-172*v/max;
    for(let i=0;i<=ticks;i++) {
      const yy=y(step*i);
      line(left,yy,right,yy,0.5,i?'#d5dfe2':muted);
      text(fmt(step*i),left-5,yy+3,8,'right',muted);
    }
    let height=bottom+20;
    if(trend) {
      const x=i=>left+(right-left)*i/Math.max(1,rows.length-1);
      const distance=Math.max(...rows.map(r=>measure(r.name,8)))+10;
      let next=-Infinity;
      rows.forEach((r,i)=>{
        const xx=x(i), yy=y(r.total);
        if(i) line(x(i-1),y(rows[i-1].total),xx,yy,1.5,'#05776e');
        if(rows.length<=60) rect(xx-1.8,yy-1.8,3.6,3.6,'#05776e');
        if(i===rows.length-1) text(fmt(r.total),xx+5,yy+3);
        if(i===rows.length-1 || (xx>=next && right-xx>=distance)) {
          const w=measure(r.name,8);
          text(r.name,Math.max(10+w/2,Math.min(width-10-w/2,xx)),bottom+14,8,'center');
          next=xx+distance;
        }
      });
    } else {
      const longest=Math.max(...rows.map(r=>measure(r.name,8.5)));
      const start=Math.max(left,Math.min(122,longest*0.71));
      const slot=(right-start)/rows.length, bar=Math.min(36,slot*0.65);
      const tilt=longest>slot-4;
      rows.forEach((r,i)=>{
        const x=start+slot*(i+0.5);
        let v=0;
        r.layers.forEach((n,j)=>{
          v+=n;
          if(n) rect(x-bar/2,y(v),bar,172*n/max,chart.legend[j].color);
        });
        text(fmt(r.total),x,y(v)-4,8.5,'center');
        if(tilt) {
          const lines=wrap(r.name,Math.min(150,(x-12)*1.36),8.5);
          lines.forEach((s,k)=>{
            text(s,x+2+k*7,bottom+10+k*7,8.5,'right',ink,-Math.PI/4);
            height=Math.max(height,bottom+18+k*7+measure(s,8.5)*0.71);
          });
        } else text(r.name,x,bottom+14,8.5,'center');
      });
    }
    if(chart.note) {text(chart.note,12,height+5,7.5,'left',muted);height+=13}
    return {ops,height:Math.ceil(height+4)};
  }

  // One vector page with an embedded TrueType subset. The identity encoding
  // indexes glyphs directly and ToUnicode keeps chemical labels searchable.
  function pdf({ops,height}) {
    const hex=n=>n.toString(16).padStart(4,'0');
    const round=n=>Number(n.toFixed(4));
    const rgb=c=>c.slice(1).match(/../g).map(v=>round(parseInt(v,16)/255)).join(' ');
    const used=new Map();
    const content=ops.map(o=>{
      const x=round(o.x), y=round(height-o.y), color=rgb(o.color);
      if(o.type==='rect') return color+' rg '+[x,y,round(o.w),round(-o.h)].join(' ')+' re f';
      if(o.type==='line') return color+' RG '+o.w+' w '+x+' '+y+' m '+round(o.x2)+' '+round(height-o.y2)+' l S';
      const a=round(Math.cos(o.angle)), b=round(-Math.sin(o.angle));
      const codes=Array.from(o.s,ch=>{
        if(!glyph(ch)) throw new Error('The embedded PDF font has no glyph for '+ch+'. Try PNG.');
        used.set(glyph(ch),ch);
        return hex(glyph(ch));
      }).join('');
      return color+' rg BT /F '+o.size+' Tf '+[a,b,-b,a,x,y].join(' ')+' Tm <'+codes+'> Tj ET';
    }).join('\n');
    const pairs=[...used].map(([id,ch])=>'<'+hex(id)+'> <'+ch.split('').map(u=>hex(u.charCodeAt(0))).join('')+'>');
    let cmap='/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n'+
      '/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n'+
      '/CMapName /ChartUnicode def /CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n';
    while(pairs.length) {
      const batch=pairs.splice(0,100);
      cmap+=batch.length+' beginbfchar\n'+batch.join('\n')+'\nendbfchar\n';
    }
    cmap+='endcmap CMapName currentdict /CMap defineresource pop end end';
    const stream=(data,extra='')=>new Blob(['<< /Length '+data.length+' '+extra+' >>\nstream\n',data,'\nendstream']);
    const ttf=bytes(font.ttf), name='/ALIMEX+DejaVuSans';
    const objects=[
      '<< /Type /Catalog /Pages 2 0 R >>',
      '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
      '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 '+width+' '+height+'] /Resources << /Font << /F 5 0 R >> >> /Contents 4 0 R >>',
      stream(content),
      '<< /Type /Font /Subtype /Type0 /BaseFont '+name+' /Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 9 0 R >>',
      '<< /Type /Font /Subtype /CIDFontType2 /BaseFont '+name+' /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor 7 0 R /CIDToGIDMap /Identity /W [0 ['+font.widths.join(' ')+']] >>',
      '<< /Type /FontDescriptor /FontName '+name+' /Flags 32 /FontBBox ['+font.bounds.join(' ')+'] /ItalicAngle 0 /Ascent '+font.ascent+' /Descent '+font.descent+' /CapHeight 729 /StemV 80 /FontFile2 8 0 R >>',
      stream(ttf,'/Length1 '+ttf.length),stream(cmap)
    ];
    const parts=[new Blob(['%PDF-1.7\n%ÿÿÿÿ\n'])];
    let offset=parts[0].size, xref='xref\n0 '+(objects.length+1)+'\n0000000000 65535 f \n';
    objects.forEach((obj,i)=>{
      xref+=String(offset).padStart(10,'0')+' 00000 n \n';
      const block=new Blob([(i+1)+' 0 obj\n',obj,'\nendobj\n']);
      parts.push(block);offset+=block.size;
    });
    parts.push(xref+'trailer\n<< /Size '+(objects.length+1)+' /Root 1 0 R >>\nstartxref\n'+offset+'\n%%EOF\n');
    return new Blob(parts,{type:'application/pdf'});
  }

  // Browsers normally tag canvas PNGs as 96 dpi. Replace the pHYs chunk so
  // manuscript editors import the figure at the same physical size as the PDF.
  function density(buffer) {
    const view=new DataView(buffer), chunk=new Uint8Array(21), meta=new DataView(chunk.buffer);
    meta.setUint32(0,9);chunk.set([112,72,89,115],4);
    meta.setUint32(8,Math.round(dpi/0.0254));meta.setUint32(12,meta.getUint32(8));chunk[16]=1;
    let crc=0xffffffff;
    for(const byte of chunk.slice(4,17)) {
      crc^=byte;
      for(let i=0;i<8;i++) crc=(crc>>>1)^((crc&1)?0xedb88320:0);
    }
    meta.setUint32(17,~crc);
    const parts=[buffer.slice(0,33),chunk];
    for(let start=33;start<buffer.byteLength;){
      const end=start+12+view.getUint32(start);
      if(view.getUint32(start+4)!==meta.getUint32(4)) parts.push(buffer.slice(start,end));
      start=end;
    }
    return new Blob(parts,{type:'image/png'});
  }

  let face;
  async function png({ops,height}) {
    if(!face) {
      face=new FontFace('ChartSans',bytes(font.ttf));
      document.fonts.add(face);
    }
    await face.load();
    const canvas=document.createElement('canvas');
    canvas.width=width*dpi/72;canvas.height=Math.ceil(height*dpi/72);
    const ctx=canvas.getContext('2d');
    ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.scale(dpi/72,dpi/72);
    ctx.fontKerning='none';
    for(const o of ops) {
      ctx.fillStyle=ctx.strokeStyle=o.color;
      if(o.type==='rect') ctx.fillRect(o.x,o.y,o.w,o.h);
      else if(o.type==='line') {
        ctx.lineWidth=o.w;ctx.beginPath();ctx.moveTo(o.x,o.y);ctx.lineTo(o.x2,o.y2);ctx.stroke();
      } else {
        ctx.save();ctx.translate(o.x,o.y);ctx.rotate(o.angle);
        ctx.font=o.size+'px ChartSans, sans-serif';ctx.fillText(o.s,0,0);ctx.restore();
      }
    }
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
    if(!blob) throw new Error('The PNG is too large for this browser. Try PDF.');
    return density(await blob.arrayBuffer());
  }

  function bind(container,chart) {
    container.replaceChildren();
    for(const format of ['PDF','PNG']) {
      const button=document.createElement('button');
      button.type='button';button.textContent=format+' ↓';button.disabled=!chart.rows.length;
      button.title='Download '+chart.title+' as '+(format==='PDF'?'vector PDF':'600 dpi PNG');
      button.setAttribute('aria-label',button.title);
      button.onclick=async()=>{
        button.disabled=true;
        try {
          const page=layout(chart);
          const blob=format==='PDF'?pdf(page):await png(page);
          const link=document.createElement('a');
          link.download=chart.file.replace(/[^a-zA-Z0-9_-]+/g,'_')+'.'+format.toLowerCase();
          link.href=URL.createObjectURL(blob);link.click();
          setTimeout(()=>URL.revokeObjectURL(link.href),30000);
        } catch(e) {alert('Figure export failed. '+e.message)}
        finally {button.disabled=false}
      };
      container.appendChild(button);
    }
  }
  return {bind};
})();
