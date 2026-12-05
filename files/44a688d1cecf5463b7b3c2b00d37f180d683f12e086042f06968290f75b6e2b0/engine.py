"""Bounded Mobilerun CLI adapter. No API key persistence, no shell invocation."""
import os, re, subprocess, time, threading
from pathlib import Path

TASKS = {
 'heroes': ('Mejorar héroes', [('heroe','Héroe(s)','Gran Centinela'),('moneda','Moneda autorizada','elixir'),('maximo','Costo máximo total (unidades)','4100000'),('cantidad','Máximo de mejoras','1')]),
 'build': ('Mejorar edificios', [('modo','Modo','Rushing ofensivo'),('objetivos','Edificios permitidos / orden','Campamentos, Castillo del clan, Laboratorio, Cuarteles, Fábrica de hechizos'),('moneda','Moneda autorizada','oro'),('maximo','Costo máximo total (unidades)','0'),('cantidad','Máximo de mejoras','1')]),
 'lab': ('Laboratorio', [('modo','Modo','Ejército predeterminado'),('ejercito','Ejército / tropas y hechizos','Dragones, Rabia, Tótem'),('moneda','Moneda autorizada','elixir'),('maximo','Costo máximo total (unidades)','0'),('cantidad','Máximo de investigaciones','1')]),
 'farm': ('Farming', [('recurso','Recurso prioritario','Elixir oscuro'),('ejercito','Ejército disponible','Usar ejército preparado'),('cantidad','Máximo de ataques','1')]),
 'games': ('Juegos del clan', [('objetivos','Preferencias de desafíos','Desafíos disponibles'),('cantidad','Máximo de desafíos','1')]),
 'capital': ('Capital del clan', [('objetivos','Preferencia de ejército','Automático: supermineros, 2 cementerios, 1 hielo'),('cantidad','Máximo de ataques','1')]),
 'rotate': ('Cambiar de cuenta', [('destino','Nombre exacto de la siguiente cuenta','')]),
}
MODES = {'modo': ['Rushing ofensivo','Rushing defensivo','Balanceado','Maxeo completo','Selección individual'], 'moneda':['oro','elixir','elixir oscuro'], 'recurso':['Elixir oscuro','Oro','Elixir','Balanceado']}
LAB_MODES=['Todas las investigaciones','Tropas y hechizos específicos','Ejército predeterminado']

def defaults():
 return {k:{'enabled':False,'settings':{f:d for f,_,d in fields}} for k,(_,fields) in TASKS.items()}

def number(value, label, lo, hi):
 try: n=int(str(value).strip())
 except (TypeError, ValueError): raise ValueError(f'{label}: introduce un entero.')
 if not lo<=n<=hi: raise ValueError(f'{label}: valor permitido {lo}–{hi}.')
 return n

def validate(profile, order, account, device, steps):
 if not account.strip(): raise ValueError('Indica la cuenta activa esperada.')
 if not re.fullmatch(r'emulator-\d+', device): raise ValueError('Selecciona un emulador válido.')
 number(steps,'Pasos',1,30)
 if sorted(order)!=sorted(TASKS): raise ValueError('Orden inválido.')
 if not any(profile[k]['enabled'] for k in order): raise ValueError('Activa al menos una tarea.')
 if profile['rotate']['enabled'] and [k for k in order if profile[k]['enabled']][-1]!='rotate': raise ValueError('Cambiar de cuenta debe ser la última tarea activa.')
 for k in order:
  if not profile[k]['enabled']: continue
  s=profile[k]['settings']
  for f, label, _ in TASKS[k][1]:
   if not str(s.get(f,'')).strip(): raise ValueError(f'{TASKS[k][0]}: falta {label}.')
  if 'cantidad' in s: number(s['cantidad'],'Cantidad',1,5)
  if 'maximo' in s: number(s['maximo'],'Costo máximo total',1,100_000_000)
  if 'moneda' in s and s['moneda'] not in MODES['moneda']: raise ValueError('Moneda no válida.')
  if k=='rotate' and s['destino'].strip().casefold()==account.strip().casefold(): raise ValueError('La cuenta de destino debe ser diferente.')

def recovery_prompt(account):
 return (f'Preflight only for Clash of Clans, expected player account: {account}. '
         'Inspect the current screenshot first. If the game displays its inactivity-disconnection dialog '
         '(Anyone there? You have been disconnected due to inactivity), the ONLY permitted tap is the '
         'visible RELOAD GAME button, once. This recovery tap is authorized even in inspection mode. '
         'Do not tap anything else, swipe, change accounts, open offers, spend resources or enter credentials. '
         'After the tap, wait for loading to finish using the wait tool if available and inspect fresh screenshots. '
         'A loading screen, black screen, or a remaining disconnect dialog is not a ready state. '
         'If the dialog returns or loading cannot be confirmed within the allowed steps, stop with failure; '
         'do not tap Reload again. If already loaded, do not tap. '
         'Verify the actual player name from its player-name label, not the clan name or a village decoration. '
         f'Only report success when the game is visibly loaded, no blocking dialog remains, and the player is confirmed as {account}. '
         'If the player cannot be verified, stop with failure. Do not perform any selected task during this preflight. '
         'Report in Spanish in one or two sentences whether reload was needed and whether the game and player are confirmed.')


def run_recovery(exe,config,device,account,key,cancel,emit):
 emit('\n=== Comprobación y recuperación del juego ===')
 result=run_task(command(exe,config,device,12,recovery_prompt(account)),key,cancel,emit,timeout=180)
 emit('Recuperación: '+result)
 return not cancel.is_set() and result.startswith('agente informó éxito')

def capital_goal(s):
 return (f'Clan Capital preference: {s["objetivos"]}. At most {s["cantidad"]} available raid attacks. '
  'Do not spend resources or change clans. Stop if no raid is available. '
  'From the home village use the Clan Capital airship near the Builder Base boat; pan to reveal the shoreline if needed. '
  'Do not confuse Clan War, clan chat, Workshop or Raid Log with the raid entry. '
  'Before starting each new raid, open the Capital army editor. Read actual troop and spell capacity, unlocked units, levels, current composition and housing costs. '
  'Default preference: fill with Super Miners (Supermineros), two Graveyard Spells (Cementerio) and one Frost Spell (Hielo) if unlocked and capacity permits. '
  'If unavailable, choose unlocked compatible troops and spells based on the visible district, capacity and levels; e.g. Super Giants with Sneaky Archers, Battle Rams and compatible support spells when available. '
  'Adapt the spell counts and fill remaining troop and spell space with unlocked compatible units. Do not assume housing costs or unlocks; verify the army editor and actual totals. '
  'If the preference explicitly specifies an alternative army, respect it when available; otherwise use the default and report substitutions. '
  'If the current army already matches, do not edit it unnecessarily. Confirm the chosen composition and full legal capacity before pressing Attack. '
  'Never initiate an attack if the army or remaining raid count cannot be verified. Do not repeat an attack with an uncertain result. '
  'If already in an active battle, do not start another raid; continue only if identity and authorized attack can be verified. '
  'Attack Now and Battle starts in are NOT completion. Once in battle, identify actual troop and spell bar, counts, deployment boundaries, remaining defenses and timer. '
  'Select and deploy troops and spells in valid locations, prioritizing the available deployment zone and useful support placements. '
  'Do not wait or inspect endlessly before deployment; use concise decisions and the supported action tools, checking the fresh battle state and remaining inventory. '
  'Use only this raid army and spells; never buy anything. If no more units remain, wait for the battle result, checking the screen again. '
  'Do not report success on the map, confirmation dialog, loading screen, or deployment screen. '
  'Completion requires a visible end-of-battle result (destruction percentage or result summary) for each authorized attack and no unresolved battle. '
  'Report the army used, completed attack count and result percentage when visible, or explicitly mark unknown values. '
  'Only in the final complete(success=true) message, include the literal token CAPITAL_RESULT_VERIFIED after verifying the end-of-battle result. '
  'If the result is unknown, finish with failure; never repeat automatically. ')


def prompt_for(k,s,account,preview=False):
 base=(f'Expected active Clash of Clans account: {account}. Verify identity before any action. '
       'If uncertain or blocked, stop and report failure. If disconnected during the task, stop; never repeat an unverified resource-spending action. Never spend gems or real money, use magic items, '
       'accept purchases, enter credentials, or perform unrelated actions. Verify the visible outcome before reporting success. ')
 if preview:
  return base+f'Only inspect the current screen; do not tap, swipe, or change anything. Assess the proposed task {TASKS[k][0]} with settings {s}. Report confirmed and unknown details briefly in Spanish; do not claim an action was performed.'
 if k=='heroes': goal=f'Improve only these heroes: {s["heroe"]}. Start at most {s["cantidad"]} upgrades, total cost no greater than {s["maximo"]} units of {s["moneda"]}. Verify hero, exact cost, currency, balance, builder and confirmation before each upgrade. A duration next to a price may be the proposed upgrade duration, not an active timer; confirm the actual status. Compare cost against the available balance, and the cost (not the balance) against the configured maximum. Verify the upgrade timer afterward.'
 elif k=='build': goal=f'Building progression mode: {s["modo"]}. Only consider these allowed buildings in order: {s["objetivos"]}. Start at most {s["cantidad"]} upgrades, total cost at most {s["maximo"]} units of {s["moneda"]}. Verify exact building, cost, builder and timer. Do not upgrade Town Hall unless explicitly listed.'
 elif k=='lab': goal=f'Laboratory mode: {s["modo"]}; selected army or research priorities: {s["ejercito"]}. Start at most {s["cantidad"]} researches costing at most {s["maximo"]} total units of {s["moneda"]}. Only consider the selected list unless mode explicitly says all research. Verify laboratory availability, cost and timer.'
 elif k=='farm': goal=f'Resource priority: {s["recurso"]}. Army preference: {s["ejercito"]}. At most {s["cantidad"]} attacks. Do not purchase troops or resources. Stop if army unavailable or conditions unclear.'
 elif k=='games': goal=f'Clan Games: {s["objetivos"]}. At most {s["cantidad"]} challenges. If not available, stop and report. Do not spend resources.'
 elif k=='capital': goal=capital_goal(s)
 else: goal=f'Switch only to the already available account with exact visible name {s["destino"]}. Do not enter passwords or verification codes, add accounts, or select any other account. Verify destination identity.'
 if k!='rotate': goal+=' Do not change accounts.'
 return base+goal+(' Use the shortest safe navigation path. Prefer labeled menus over guessing objects. '
  'Use the available swipe tool to scroll lists or pan a map when the required target is off-screen. '
  'Choose start and end coordinates inside the current visible scrollable or map area using the current screenshot. '
  'Use a purposeful single swipe, then inspect a fresh screenshot before deciding what to do next. '
  'Do not substitute a tap for a scroll, and do not guess coordinates outside the screenshot. '
  'If the previous action opened an unrelated screen, close it safely and choose a different verified route; '
  'do not repeat an action that already failed in the same screen state. '
  'Do not swipe or tap through purchase, confirmation or resource-spending controls unintentionally. '
  'Keep intermediate commentary to one short sentence; use the required complete tool-call syntax. '
  'Avoid redundant observations; verify fresh screen evidence for consequential actions. '
  'Report briefly in Spanish, distinguish completed and unverified actions.')

def command(exe,config,device,steps,prompt):
 return [exe,'run',prompt,'--config',str(config),'--no-stream','--no-reasoning','--vision','--steps',str(steps),'-d',device]

def env_for(key):
 return dict(os.environ,OPENROUTER_API_KEY=key,PYTHONUTF8='1',PYTHONIOENCODING='utf-8')

def stop_process(proc):
 if proc.poll() is not None: return
 if os.name=='nt':
  try: subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
  except (OSError,subprocess.TimeoutExpired): pass
 if proc.poll() is None: proc.kill()

def run_task(args,key,cancel,emit,timeout=180):
 if cancel.is_set(): return 'cancelado'
 proc=subprocess.Popen(args,env=env_for(key),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 lines=[]
 def reader():
  with proc.stdout as stream:
   for line in stream:
    line=line.rstrip().replace(key,'[CLAVE OCULTA]') if key else line.rstrip()
    lines.append(line); emit(line)
 t=threading.Thread(target=reader,daemon=True); t.start()
 start=time.monotonic()
 while proc.poll() is None:
  if cancel.wait(.15) or time.monotonic()-start>timeout:
   stop_process(proc); proc.wait(timeout=10); t.join(2)
   emit(f'Duración: {time.monotonic()-start:.1f} s. Resultado no verificado; no repetir automáticamente.')
   return 'cancelado' if cancel.is_set() else 'tiempo agotado'
 t.join(3)
 emit(f'Duración: {time.monotonic()-start:.1f} s.')
 if cancel.is_set(): return 'cancelado'
 # A textual success is not proof of a game action. Fail closed on ambiguity.
 clean=[re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',x) for x in lines]
 if proc.returncode!=0 or any('Goal failed:' in x for x in clean): return 'error del agente'
 if any('Goal achieved:' in x for x in clean):
  if 'CAPITAL_RESULT_VERIFIED' in ' '.join(args) and not any('CAPITAL_RESULT_VERIFIED' in x for x in clean[next(i for i,x in enumerate(clean) if 'Goal achieved:' in x):]): return 'resultado indeterminado: fin de ataque no informado; no repetir automáticamente'
  return 'agente informó éxito; verificar visualmente'
 return 'resultado indeterminado'
