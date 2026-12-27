'''
Juego de pruebas de DronLink con interfaz gráfica.

    python prueba_grafica.py

Usa el mismo catálogo de pruebas que la versión de consola (casos.py). Se explica en MANUAL.md
'''
import logging
import math
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import codigo
import nucleo

COLORES = {nucleo.OK: '#1b7f3b', nucleo.FALLO: '#c62828', nucleo.ERROR: '#8e24aa', nucleo.OMITIDA: '#8a6d00',
           'EN CURSO': '#1565c0'}
MODOS = {'Simulado (no necesita nada)': nucleo.SIMULADO, 'SITL (simulador ArduCopter)': nucleo.SITL,
         'Dron real': nucleo.REAL}
MARCADA, SIN_MARCAR = '☑', '☐'


class RegistroEnCola(logging.Handler):
    '''Lleva a la ventana los avisos de la librería'''

    def __init__(self, cola):
        super().__init__(logging.INFO)
        self.cola = cola

    def emit(self, record):
        self.cola.put(('texto', '    [%s] %s' % (record.levelname, record.getMessage())))


class Ventana:
    def __init__(self, raiz):
        self.raiz = raiz
        self.casos = nucleo.carga_casos()
        self.ejecutor = None
        self.cola = queue.Queue()   # tkinter solo se puede usar desde el thread principal
        self.resultados = {}
        self.estela = []
        raiz.title('Juego de pruebas de DronLink (Python)')
        raiz.geometry('1360x860')
        raiz.minsize(1100, 700)
        raiz.protocol('WM_DELETE_WINDOW', self.cerrar)
        self._crea_controles()
        self._crea_lista()
        self._crea_panel()
        self._cambia_modo()
        logging.getLogger().addHandler(RegistroEnCola(self.cola))
        logging.getLogger().setLevel(logging.INFO)
        self._atiende_cola()
        self._refresca_telemetria()
        self._sigue_codigo()

    # --------------------------------------------------------------- construcción de la ventana
    def _crea_controles(self):
        marco = ttk.Frame(self.raiz, padding=8)
        marco.pack(fill='x')
        ttk.Label(marco, text='Probar contra:').pack(side='left')
        self.modo = tk.StringVar(value=list(MODOS)[0])
        self.lista_modos = ttk.Combobox(marco, textvariable=self.modo, values=list(MODOS), state='readonly', width=28)
        self.lista_modos.pack(side='left', padx=(4, 12))
        self.lista_modos.bind('<<ComboboxSelected>>', lambda e: self._cambia_modo())
        ttk.Label(marco, text='Conexión:').pack(side='left')
        self.conexion = tk.StringVar()
        self.campo_conexion = ttk.Entry(marco, textvariable=self.conexion, width=22)
        self.campo_conexion.pack(side='left', padx=(4, 8))
        ttk.Label(marco, text='Baudios:').pack(side='left')
        self.baudios = tk.StringVar(value='115200')
        self.campo_baudios = ttk.Entry(marco, textvariable=self.baudios, width=8)
        self.campo_baudios.pack(side='left', padx=(4, 12))
        self.permitir = tk.BooleanVar()
        self.casilla_vuelo = ttk.Checkbutton(marco, text='Permitir que el dron real vuele', variable=self.permitir)
        self.casilla_vuelo.pack(side='left')

        marco = ttk.Frame(self.raiz, padding=(8, 0, 8, 8))
        marco.pack(fill='x')
        self.boton_ejecutar = ttk.Button(marco, text='Ejecutar las marcadas', command=self.ejecutar)
        self.boton_ejecutar.pack(side='left')
        self.boton_detener = ttk.Button(marco, text='Detener', command=self.detener, state='disabled')
        self.boton_detener.pack(side='left', padx=4)
        ttk.Button(marco, text='Marcar todas', command=lambda: self._marca(True)).pack(side='left', padx=(12, 4))
        ttk.Button(marco, text='Desmarcar todas', command=lambda: self._marca(False)).pack(side='left')
        ttk.Button(marco, text='Marcar las que fallan', command=self._marca_fallos).pack(side='left', padx=4)
        self.boton_informe = ttk.Button(marco, text='Guardar informe...', command=self.guardar_informe, state='disabled')
        self.boton_informe.pack(side='left', padx=(12, 0))
        self.resumen = tk.StringVar(value='Marca las pruebas y pulsa Ejecutar')
        ttk.Label(marco, textvariable=self.resumen, font=('Segoe UI', 10, 'bold')).pack(side='right')
        self.progreso = ttk.Progressbar(self.raiz)
        self.progreso.pack(fill='x', padx=8)

    def _crea_lista(self):
        self.division = ttk.PanedWindow(self.raiz, orient='horizontal')
        self.division.pack(fill='both', expand=True, padx=8, pady=8)
        marco = ttk.Frame(self.division)
        self.division.add(marco, weight=3)
        self.arbol = ttk.Treeview(marco, columns=('codigo', 'estado', 'tiempo'), selectmode='browse')
        for columna, texto, ancho in (('#0', 'Prueba', 330), ('codigo', 'Código', 60), ('estado', 'Resultado', 85),
                                      ('tiempo', 'Tiempo', 65)):
            self.arbol.heading(columna, text=texto)
            self.arbol.column(columna, width=ancho, stretch=columna == '#0', anchor='w')
        barra = ttk.Scrollbar(marco, command=self.arbol.yview)
        self.arbol.configure(yscrollcommand=barra.set)
        barra.pack(side='right', fill='y')
        self.arbol.pack(side='left', fill='both', expand=True)
        for estado, color in COLORES.items():
            self.arbol.tag_configure(estado, foreground=color)
        self.marcadas = {}
        for c in self.casos:
            if not self.arbol.exists(c.grupo):
                self.arbol.insert('', 'end', c.grupo, open=True)
            self.marcadas[c.codigo] = True
            self.arbol.insert(c.grupo, 'end', c.codigo, values=(c.codigo, '', ''))
        self._pinta_marcas()
        self.arbol.bind('<ButtonRelease-1>', self._clic)
        self.arbol.bind('<space>', lambda e: self._alterna(self.arbol.focus()))
        self.arbol.bind('<<TreeviewSelect>>', lambda e: self._muestra_detalle())

    def _crea_panel(self):
        marco = ttk.Frame(self.division)
        self.division.add(marco, weight=2)
        arriba = ttk.Frame(marco)
        arriba.pack(fill='x')
        dron = ttk.LabelFrame(arriba, text='Dron', padding=6)
        dron.pack(side='right', padx=(6, 0))
        self.detalle = tk.Text(arriba, height=11, width=30, wrap='word', font=('Segoe UI', 10), state='disabled',
                               relief='flat', background=self.raiz.cget('background'))
        self.detalle.pack(side='left', fill='both', expand=True)

        # código de la función que se está probando, con la línea en curso resaltada
        marco_codigo = ttk.LabelFrame(marco, text='Código que se está probando', padding=4)
        marco_codigo.pack(fill='both', expand=True, pady=6)
        self.titulo_codigo = tk.StringVar(value='Selecciona una prueba para ver el código que comprueba')
        ttk.Label(marco_codigo, textvariable=self.titulo_codigo, font=('Consolas', 10, 'bold'),
                  foreground=COLORES['EN CURSO']).pack(fill='x')
        barra = ttk.Scrollbar(marco_codigo)
        barra.pack(side='right', fill='y')
        self.codigo = tk.Text(marco_codigo, wrap='none', height=16, font=('Consolas', 9), state='disabled',
                              yscrollcommand=barra.set)
        self.codigo.pack(fill='both', expand=True)
        barra.configure(command=self.codigo.yview)
        self.codigo.tag_configure('numero', foreground='#999999')
        self.codigo.tag_configure('comentario', foreground='#5c8a5c')
        self.codigo.tag_configure('cabecera', foreground=COLORES['EN CURSO'], font=('Consolas', 9, 'bold'))
        self.codigo.tag_configure('actual', background='#ffe082')
        self.codigo_visible = None      # (fichero, línea) de la función que se está mostrando
        self.mapa = tk.Canvas(dron, width=180, height=180, background='white', highlightthickness=1,
                              highlightbackground='#bbbbbb')
        self.mapa.pack(side='left')
        self.telemetria = tk.StringVar(value='Sin conexión')
        ttk.Label(dron, textvariable=self.telemetria, font=('Consolas', 10), justify='left').pack(
            side='left', anchor='n', padx=10)

        registro = ttk.LabelFrame(marco, text='Registro', padding=4)
        registro.pack(fill='both', expand=True)
        barra = ttk.Scrollbar(registro)
        barra.pack(side='right', fill='y')
        self.registro = tk.Text(registro, wrap='word', height=12, font=('Consolas', 9), state='disabled', yscrollcommand=barra.set)
        self.registro.pack(fill='both', expand=True)
        barra.configure(command=self.registro.yview)
        for estado, color in COLORES.items():
            self.registro.tag_configure(estado, foreground=color)
        self.registro.tag_configure('llamada', foreground='#00695c')
        self.ultima_llamada = None

    # --------------------------------------------------------------- lista de pruebas
    def _pinta_marcas(self):
        for grupo in self.arbol.get_children():
            hijos = self.arbol.get_children(grupo)
            todas = all(self.marcadas[h] for h in hijos)
            self.arbol.item(grupo, text='%s  %s' % (MARCADA if todas else SIN_MARCAR, grupo))
        for c in self.casos:
            self.arbol.item(c.codigo, text='%s  %s' % (MARCADA if self.marcadas[c.codigo] else SIN_MARCAR, c.titulo))

    def _clic(self, evento):
        # se marca o desmarca al hacer clic en la casilla, que es el principio del texto
        fila = self.arbol.identify_row(evento.y)
        if not fila or self.arbol.identify_column(evento.x) != '#0':
            return
        if 'indicator' in self.arbol.identify_element(evento.x, evento.y):
            return
        x = self.arbol.bbox(fila, '#0')[0]
        if evento.x - x < 40:
            self._alterna(fila)

    def _alterna(self, fila):
        if fila in self.marcadas:
            self.marcadas[fila] = not self.marcadas[fila]
        elif fila:
            hijos = self.arbol.get_children(fila)
            valor = not all(self.marcadas[h] for h in hijos)
            self.marcadas.update({h: valor for h in hijos})
        self._pinta_marcas()

    def _marca(self, valor):
        self.marcadas = {c: valor for c in self.marcadas}
        self._pinta_marcas()

    def _marca_fallos(self):
        self.marcadas = {c: c in self.resultados and self.resultados[c].estado in (nucleo.FALLO, nucleo.ERROR)
                         for c in self.marcadas}
        self._pinta_marcas()

    def _muestra_detalle(self):
        fila = self.arbol.focus()
        texto = ''
        for c in self.casos:
            if c.codigo == fila:
                texto = '%s  %s\n\n%s\n\nModos: %s%s' % (c.codigo, c.titulo, c.descripcion, ', '.join(c.modos),
                                                         '. El dron vuela' if c.vuela else '')
                r = self.resultados.get(fila)
                if r:
                    texto += '\nResultado: %s. %s' % (r.estado, r.detalle)
        self.detalle.configure(state='normal')
        self.detalle.delete('1.0', 'end')
        self.detalle.insert('1.0', texto)
        self.detalle.configure(state='disabled')

        if fila in self.marcadas and str(self.boton_ejecutar['state']) == 'normal':
            # si no hay pruebas en marcha enseño el código que comprueba la que se ha seleccionado
            c = next(c for c in self.casos if c.codigo == fila)
            self.titulo_codigo.set('%s comprueba: %s' % (c.codigo, ', '.join(c.funciones)))
            self._pinta_codigo([f for n in c.funciones for f in codigo.fragmentos(n)])
            self.codigo_visible = None

    def _pinta_codigo(self, fragmentos):
        self.codigo.configure(state='normal')
        self.codigo.delete('1.0', 'end')
        for f in fragmentos:
            if len(fragmentos) > 1:
                self.codigo.insert('end', '%s   %s\n' % (f.nombre, f.lugar), 'cabecera')
            for i, linea in enumerate(f.texto.split('\n')):
                self.codigo.insert('end', '%4d  ' % (f.linea + i), 'numero')
                self.codigo.insert('end', linea + '\n', 'comentario' if linea.strip().startswith('#') else ())
            if len(fragmentos) > 1:
                self.codigo.insert('end', '\n')
        self.codigo.configure(state='disabled')

    def _sigue_codigo(self):
        # resalta la línea de la librería por la que va la prueba en este instante
        posicion = self.ejecutor.posicion() if self.ejecutor else None
        if posicion:
            f, linea = posicion
            if self.codigo_visible != f.lugar:
                self._pinta_codigo([f])
                self.codigo_visible = f.lugar
            self.titulo_codigo.set('%s   en %s, línea %d' % (f.nombre, f.fichero, linea))
            n = linea - f.linea + 1
            self.codigo.tag_remove('actual', '1.0', 'end')
            self.codigo.tag_add('actual', '%d.0' % n, '%d.0' % (n + 1))
            self.codigo.see('%d.0' % n)
        else:
            self.codigo.tag_remove('actual', '1.0', 'end')
        self.raiz.after(60, self._sigue_codigo)

    # --------------------------------------------------------------- ejecución
    def _cambia_modo(self):
        modo = MODOS[self.modo.get()]
        self.conexion.set({nucleo.SIMULADO: '', nucleo.SITL: '', nucleo.REAL: 'com3'}[modo])
        self.campo_conexion.configure(state='disabled' if modo == nucleo.SIMULADO else 'normal')
        self.campo_baudios.configure(state='normal' if modo == nucleo.REAL else 'disabled')
        self.casilla_vuelo.configure(state='normal' if modo == nucleo.REAL else 'disabled')
        self.permitir.set(False)

    def ejecutar(self):
        casos = [c for c in self.casos if self.marcadas[c.codigo]]
        modo = MODOS[self.modo.get()]
        conexion = self.conexion.get().strip() or None
        if not casos:
            messagebox.showinfo('Pruebas', 'No hay ninguna prueba marcada')
            return
        if modo == nucleo.REAL:
            if not conexion or not self.baudios.get().isdigit():
                messagebox.showerror('Pruebas', 'Indica la conexión (por ejemplo com3) y los baudios')
                return
            if self.permitir.get() and not messagebox.askokcancel(
                    'El dron va a volar', 'El dron REAL va a armar los motores, despegar y moverse unos 10 metros.\n\n'
                    'Comprueba que la zona está despejada y ten la emisora a mano para tomar el control.\n\n¿Continuar?',
                    icon='warning', default='cancel'):
                return
        self.resultados = {}
        self.estela = []
        for c in self.casos:
            self.arbol.item(c.codigo, values=(c.codigo, '', ''), tags=())
        self.registro.configure(state='normal')
        self.registro.delete('1.0', 'end')
        self.registro.configure(state='disabled')
        self.progreso.configure(maximum=len(casos), value=0)
        self.resumen.set('Ejecutando...')
        self.boton_ejecutar.configure(state='disabled')
        self.boton_informe.configure(state='disabled')
        self.boton_detener.configure(state='normal')
        self.lista_modos.configure(state='disabled')

        baudios = int(self.baudios.get()) if modo == nucleo.REAL else 115200
        self.ejecutor = nucleo.Ejecutor(modo, conexion, baudios, self.permitir.get(),
                                        registro=lambda t: self.cola.put(('texto', t)),
                                        al_empezar=lambda c: self.cola.put(('empieza', c)),
                                        al_acabar=lambda r: self.cola.put(('acaba', r)),
                                        al_llamar=lambda ll: self.cola.put(('llamada', ll)))
        threading.Thread(target=self._trabaja, args=[casos], daemon=True).start()

    def _trabaja(self, casos):
        error = None
        try:
            self.ejecutor.ejecuta(casos)
        except Exception as e:
            error = str(e)
        self.cola.put(('fin', error))

    def detener(self):
        self.ejecutor.cancelado = True
        self.boton_detener.configure(state='disabled')
        self.resumen.set('Se detendrá al acabar la prueba en curso...')

    def _escribe(self, texto, estado=None):
        self.registro.configure(state='normal')
        self.registro.insert('end', texto + '\n', estado or ())
        self.registro.see('end')
        self.registro.configure(state='disabled')

    def _atiende_cola(self):
        try:
            while True:
                tipo, dato = self.cola.get_nowait()
                if tipo == 'texto':
                    self._escribe(dato)
                elif tipo == 'empieza':
                    self._escribe('%s %s' % (dato.codigo, dato.titulo), 'EN CURSO')
                    self.arbol.item(dato.codigo, values=(dato.codigo, 'EN CURSO', ''), tags=('EN CURSO',))
                    self.arbol.see(dato.codigo)
                elif tipo == 'llamada':
                    if str(dato) != self.ultima_llamada:    # no repito las llamadas iguales seguidas
                        self.ultima_llamada = str(dato)
                        self._escribe('  > %s   (%s)%s' % (dato, dato.fragmento.lugar,
                                                           '  [preparación]' if dato.preparacion else ''), 'llamada')
                        # enseño la función aunque sea tan rápida que no dé tiempo a verla en marcha
                        self._pinta_codigo([dato.fragmento])
                        self.codigo_visible = dato.fragmento.lugar
                        self.titulo_codigo.set('%s   en %s' % (dato, dato.fragmento.lugar))
                elif tipo == 'acaba':
                    self._anota(dato)
                elif tipo == 'fin':
                    self._termina(dato)
        except queue.Empty:
            pass
        self.raiz.after(50, self._atiende_cola)

    def _anota(self, r):
        self.resultados[r.caso.codigo] = r
        self.arbol.item(r.caso.codigo, values=(r.caso.codigo, r.estado, '%.1f s' % r.segundos), tags=(r.estado,))
        self._escribe('  %s %s' % (r.estado, r.detalle), r.estado)
        self.progreso.step(1) if self.progreso['value'] + 1 < self.progreso['maximum'] else \
            self.progreso.configure(value=self.progreso['maximum'])
        self._muestra_detalle()

    def _termina(self, error):
        s = self.ejecutor.resumen()
        self.resumen.set('%d OK, %d fallos, %d errores, %d omitidas' % (
            s[nucleo.OK], s[nucleo.FALLO], s[nucleo.ERROR], s[nucleo.OMITIDA]))
        self.boton_ejecutar.configure(state='normal')
        self.boton_detener.configure(state='disabled')
        self.boton_informe.configure(state='normal')
        self.lista_modos.configure(state='readonly')
        if error:
            self._escribe(error, nucleo.FALLO)
            messagebox.showerror('Pruebas', error)

    def guardar_informe(self):
        fichero = filedialog.asksaveasfilename(defaultextension='.txt', initialfile='informe_dronlink_python.txt',
                                               filetypes=[('Texto', '*.txt')])
        if fichero:
            with open(fichero, 'w', encoding='utf-8') as f:
                f.write(self.ejecutor.informe())

    # --------------------------------------------------------------- telemetría
    def _refresca_telemetria(self):
        contexto = self.ejecutor.contexto if self.ejecutor else None
        dron = contexto.dron if contexto else None
        if contexto and contexto._extra:
            dron = contexto._extra[-1][0]   # el dron adicional que usa la prueba en curso
        if dron and dron.state != 'disconnected' and dron.alt is not None and dron.heading is not None:
            x, y = dron.position[:2]
            self.telemetria.set('Estado  %s\nModo    %s\nAltura  %.1f m\nRumbo   %.0f°\nVeloc.  %.1f m/s\nNorte   %.1f m\n'
                                'Este    %.1f m' % (dron.state, dron.flightMode, dron.alt, dron.heading,
                                                    dron.groundSpeed or 0, x, y))
            self.estela = (self.estela + [(x, y)])[-300:]
            self._pinta_mapa(dron.heading)
        elif not dron:
            self.telemetria.set('Sin conexión')
        self.raiz.after(200, self._refresca_telemetria)

    def _pinta_mapa(self, rumbo):
        self.mapa.delete('all')
        lado = 180
        alcance = max(15, 1.1 * max(max(abs(x), abs(y)) for x, y in self.estela))
        escala = lado / 2 / alcance

        def pixel(x, y):    # el norte está arriba
            return lado / 2 + y * escala, lado / 2 - x * escala
        self.mapa.create_line(0, lado / 2, lado, lado / 2, fill='#dddddd')
        self.mapa.create_line(lado / 2, 0, lado / 2, lado, fill='#dddddd')
        self.mapa.create_text(lado / 2 + 8, 8, text='N', fill='#888888')
        self.mapa.create_text(4, lado - 8, text='±%d m' % alcance, anchor='w', fill='#888888')
        if len(self.estela) > 1:
            self.mapa.create_line(*[c for p in self.estela for c in pixel(*p)], fill='#90caf9', width=2)
        x, y = pixel(*self.estela[-1])
        a = math.radians(rumbo)
        self.mapa.create_oval(x - 5, y - 5, x + 5, y + 5, fill='#1565c0', outline='')
        self.mapa.create_line(x, y, x + 14 * math.sin(a), y - 14 * math.cos(a), fill='#1565c0', width=2)

    def cerrar(self):
        if self.ejecutor and str(self.boton_ejecutar['state']) == 'disabled':
            if not messagebox.askokcancel('Pruebas', 'Hay pruebas en marcha. Si cierras ahora, un dron en vuelo se queda '
                                                     'sin control desde este programa.\n\n¿Cerrar de todas formas?'):
                return
            from sitl import cierra_todos
            cierra_todos()
        self.raiz.destroy()
        os._exit(0)


if __name__ == '__main__':
    raiz = tk.Tk()
    Ventana(raiz)
    raiz.mainloop()
