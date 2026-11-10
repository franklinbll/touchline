import { useId, useRef, useState } from 'react'
import { clamp, moveHandle, setProbability, type Probabilities } from './probabilities'

export default function ProbabilitySelector({values,onChange}:{values:Probabilities;onChange:(v:Probabilities)=>void}) {
  const bar = useRef<HTMLDivElement>(null), help = useId()
  // A blank field is only an editing draft; the valid distribution stays unchanged.
  const [emptyInput, setEmptyInput] = useState<number|null>(null)
  const positions = [values[0], 100-values[2]]
  return <div className="probability-selector">
    <div className="probability-labels">{values.map((v,i)=><div key={i}><span>{['Home win','Draw','Away win'][i]}</span><strong>{v}%</strong></div>)}</div>
    <div className="probability-bar" ref={bar}>
      {values.map((v,i)=><div key={i} className={'segment segment-'+i} style={{width:v+'%'}}>{v>=12?`${v}%`:''}</div>)}
      {positions.map((position,i)=><button key={i} type="button" role="slider" className="probability-handle" style={{left:position+'%',marginLeft:positions[0]===positions[1]?(i===0?-8:8):0}}
        aria-label={i===0?'Home / draw boundary':'Draw / away boundary'} aria-valuemin={i===0?0:positions[0]} aria-valuemax={i===0?positions[1]:100} aria-valuenow={position}
        aria-valuetext={`Home ${values[0]}%, draw ${values[1]}%, away ${values[2]}%`} aria-describedby={help}
        onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId)}}
        onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId)&&bar.current){const rect=bar.current.getBoundingClientRect();onChange(moveHandle(values,i,clamp((e.clientX-rect.left)/rect.width*100)))}}}
        onPointerUp={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId)}}
        onKeyDown={e=>{const delta:Record<string,number>={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1,PageDown:-10,PageUp:10};if(e.key in delta||e.key==='Home'||e.key==='End'){e.preventDefault();onChange(moveHandle(values,i,e.key==='Home'?0:e.key==='End'?100:position+delta[e.key]))}}}
      />)}
    </div>
    <div className="probability-inputs">{values.map((v,i)=><label key={i}>{['Home','Draw','Away'][i]} %<input type="number" min={0} max={100} step={1} required value={emptyInput===i?'':v}
      onChange={e=>{
        if(e.target.value==='' || !Number.isFinite(e.target.valueAsNumber)) {
          setEmptyInput(i)
          return
        }
        setEmptyInput(null)
        onChange(setProbability(values,i,e.target.valueAsNumber))
      }}
      onBlur={()=>setEmptyInput(null)}/></label>)}</div>
    <p className="valid">✓ Total 100%</p><p className="small muted" id={help}>Arrow keys adjust by 1%; Page Up / Down by 10%. Number edits keep the next outcome where possible and adjust the remainder. Leaving a blank field restores its last value.</p>
  </div>
}

