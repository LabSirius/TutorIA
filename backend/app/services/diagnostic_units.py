"""Diagnostic data per course unit, used by the `diagnostic` prompt.

Copied verbatim from Dra. Grajales's "Lógica Pedagógica y Reglas de
Adaptabilidad" v1.4, sections 10 and 11. Do not add typical errors here that a
teacher has not documented. `errors_validated` is False for the units whose
curriculum documents no typical errors yet: the guide asks to validate those
with the teacher before the pilot.
"""

DIAGNOSTIC_UNITS: list[dict] = [{'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 1 — Fundamentos del pensamiento computacional',
  'prerrequisitos_concepto': 'Ninguno: es la unidad introductoria del curso nivelatorio.',
  'errores_tipicos_concepto': 'confundir un algoritmo con el código que lo implementa; creer que '
                              "'descomponer un problema' es lo mismo que enumerar pasos sin "
                              'abstracción; no distinguir entrada/proceso/salida en un problema '
                              'sencillo.',
  'objetivos_aprendizaje_modulo': 'Descomponer un problema en partes manejables, reconocer '
                                  'patrones, abstraer detalles irrelevantes y diseñar un algoritmo '
                                  'en pseudocódigo o diagrama de flujo antes de escribir código.',
  'errors_validated': False},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 2 — Variables, tipos de datos y operadores',
  'prerrequisitos_concepto': 'Unidad 1 (pensamiento computacional, noción de algoritmo y de '
                             'entrada/proceso/salida).',
  'errores_tipicos_concepto': "Confunde el tipo string ('5') con el entero (5); intenta operar "
                              'aritméticamente sobre strings ingresados con input() sin convertir. '
                              'Usa el operador = (asignación) en lugar de == (comparación) dentro '
                              'de condiciones.',
  'objetivos_aprendizaje_modulo': 'Declarar variables, distinguir tipos de datos fundamentales '
                                  '(int, float, str, bool) y sus conversiones, y usar operadores '
                                  'aritméticos, de comparación y lógicos correctamente.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 3 — Estructuras de control: condicionales y ciclos',
  'prerrequisitos_concepto': 'Unidad 2 (variables, operadores de comparación y lógicos '
                             'and/or/not).',
  'errores_tipicos_concepto': 'Error de indentación: cree que Python usa llaves { } como otros '
                              'lenguajes. Bucle infinito por olvidar actualizar la variable de '
                              'control en un while. Confunde break (sale del ciclo) con continue '
                              '(salta a la siguiente iteración).',
  'objetivos_aprendizaje_modulo': 'Usar if/elif/else, condiciones compuestas, ciclos while y for, '
                                  'y controlar el flujo con break, continue y pass.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 4 — Funciones',
  'prerrequisitos_concepto': 'Unidad 3 (estructuras de control, especialmente condicionales, que '
                             'suelen usarse dentro del cuerpo de una función).',
  'errores_tipicos_concepto': 'Olvida el return: escribe una función que calcula un resultado pero '
                              'no lo devuelve. Error de alcance: intenta modificar una variable '
                              'global dentro de una función sin declarar global, o confunde '
                              'variables locales con globales.',
  'objetivos_aprendizaje_modulo': 'Definir e invocar funciones con parámetros y valores por '
                                  'defecto, comprender el alcance local/global, y documentar '
                                  'funciones con docstrings.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 5 — Estructuras de datos: listas, tuplas, diccionarios y conjuntos',
  'prerrequisitos_concepto': 'Unidad 4 (funciones, para poder operar sobre colecciones dentro de '
                             'funciones) y Unidad 3 (ciclos, para recorrer estructuras).',
  'errores_tipicos_concepto': 'Error IndexError: accede a un índice fuera del rango de la lista. '
                              'Confunde lista mutable con tupla inmutable e intenta modificar una '
                              'tupla directamente.',
  'objetivos_aprendizaje_modulo': 'Crear y operar listas, tuplas, diccionarios y conjuntos; elegir '
                                  'la estructura adecuada según el problema; usar comprensión de '
                                  'listas.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 6 — Cadenas de texto (strings)',
  'prerrequisitos_concepto': 'Unidad 5 (los strings se comportan como secuencias, de forma análoga '
                             'a las listas: indexación y slicing).',
  'errores_tipicos_concepto': 'confundir indexación de strings con la de listas al intentar '
                              'modificar un carácter directamente (los strings son inmutables); '
                              'confundir find() (devuelve índice o -1) con in (devuelve booleano).',
  'objetivos_aprendizaje_modulo': 'Operar strings como secuencias (indexación, slicing), '
                                  'transformarlos y buscarlos con sus métodos, y formatearlos con '
                                  'f-strings.',
  'errors_validated': False},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 7 — Manejo de archivos y excepciones',
  'prerrequisitos_concepto': 'Unidad 6 (procesamiento de texto, relevante para leer y escribir '
                             'contenido de archivos) y Unidad 4 (control de flujo con funciones).',
  'errores_tipicos_concepto': 'Olvida cerrar el archivo o no usa el gestor with, generando pérdida '
                              'o corrupción de datos.',
  'objetivos_aprendizaje_modulo': 'Abrir, leer y escribir archivos de texto y CSV con el gestor '
                                  'with, y manejar excepciones con try/except/else/finally.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 8 — Módulos, paquetes y buenas prácticas',
  'prerrequisitos_concepto': 'Unidad 7 (haber escrito ya programas completos que empiezan a '
                             'requerir organización en varios archivos).',
  'errores_tipicos_concepto': 'confundir import module con from module import función y no '
                              'entender la diferencia de espacio de nombres; no saber distinguir '
                              'un error de instalación (paquete no encontrado) de un error de '
                              'código.',
  'objetivos_aprendizaje_modulo': 'Importar módulos y paquetes, instalar librerías con pip, y '
                                  'aplicar buenas prácticas de código (PEP 8, nombres '
                                  'significativos, depuración sistemática).',
  'errors_validated': False},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 9.1 — NumPy (computación numérica)',
  'prerrequisitos_concepto': 'Unidad 5 (listas de Python, para contrastar con arrays) y Unidad 8 '
                             '(import de librerías externas).',
  'errores_tipicos_concepto': 'Intenta aplicar operaciones de NumPy sobre listas de Python '
                              'directamente, sin convertir primero con np.array(). El resultado es '
                              'inesperado o genera TypeError. Confunde la multiplicación elemento '
                              'a elemento (array * array) con el producto matricial (np.matmul()). '
                              'Error de broadcasting: intenta operar arrays con formas '
                              'incompatibles sin entender las reglas de broadcasting. Genera '
                              'ValueError difícil de interpretar.',
  'objetivos_aprendizaje_modulo': 'Crear y operar arrays de NumPy, distinguirlos de las listas de '
                                  'Python, aplicar operaciones vectorizadas y broadcasting, y usar '
                                  'funciones matemáticas y de álgebra lineal básicas.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 9.2 — pandas (análisis de datos tabulares)',
  'prerrequisitos_concepto': 'Unidad 9.1 (NumPy, ya que pandas se construye sobre arrays) y Unidad '
                             '7 (lectura de archivos CSV).',
  'errores_tipicos_concepto': "Usa corchetes simples df['columna'] cuando necesita df[['columna']] "
                              'para obtener un DataFrame en lugar de una Serie. Modifica una copia '
                              'del DataFrame en lugar del original (SettingWithCopyWarning), al '
                              'encadenar operaciones de selección y asignación. No revisa los '
                              'tipos de datos (dtypes) antes de operar: una columna que parece '
                              'numérica puede estar en formato string. Confunde groupby() con una '
                              'operación de filtrado: groupby() agrupa para operar en cada grupo, '
                              'no filtra filas.',
  'objetivos_aprendizaje_modulo': 'Crear y manipular Series y DataFrames, inspeccionar y limpiar '
                                  'datos, y transformar y combinar conjuntos de datos tabulares.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 9.3 — matplotlib y seaborn (visualización de datos)',
  'prerrequisitos_concepto': 'Unidad 9.2 (pandas, para graficar datos tabulares) y Unidad 9.1 '
                             '(NumPy, para datos numéricos base).',
  'errores_tipicos_concepto': 'No llama a plt.show() o trabaja fuera de Jupyter: la figura se crea '
                              'pero no se muestra (en scripts .py se requiere plt.show() '
                              'explícito). Olvida agregar etiquetas de ejes y título, entregando '
                              'gráficas informáticamente correctas pero comunicativamente vacías.',
  'objetivos_aprendizaje_modulo': 'Construir gráficas de línea, barras, dispersión e histograma '
                                  'con matplotlib, personalizarlas adecuadamente, y usar seaborn '
                                  'para gráficas estadísticas.',
  'errors_validated': True},
 {'subject': 'Programación I (Python)',
  'nombre_modulo': 'Unidad 9.4 — scikit-learn (introducción al aprendizaje automático)',
  'prerrequisitos_concepto': 'Unidad 9.2 (pandas, para preparar los datos) y Unidad 9.1 (NumPy, '
                             'para el manejo numérico subyacente).',
  'errores_tipicos_concepto': 'Aplica el escalado (fit_transform) sobre todo el dataset antes de '
                              "dividir en train/test, generando data leakage: el modelo 've' "
                              'información del conjunto de prueba durante el entrenamiento. '
                              'Confunde fit() con predict(): fit() entrena el modelo; predict() '
                              'genera predicciones. Llamar predict() sin fit() previo genera '
                              'NotFittedError. Interpreta un accuracy alto como indicador '
                              'suficiente de buen modelo en datasets desbalanceados.',
  'objetivos_aprendizaje_modulo': 'Ejecutar el flujo completo de un proyecto de aprendizaje '
                                  'automático: preprocesamiento, división train/test, '
                                  'entrenamiento, predicción y evaluación con métricas apropiadas.',
  'errors_validated': True},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 1 — Lógica proposicional y razonamiento matemático',
  'prerrequisitos_concepto': 'Ninguno: es la unidad introductoria del curso nivelatorio.',
  'errores_tipicos_concepto': "Confunde el condicional lógico con la causalidad: 'si p entonces q' "
                              'no significa que p cause q. Error en la negación del condicional: '
                              "niega 'si p entonces q' como 'si no p entonces no q' (lo correcto "
                              "es 'p y no q').",
  'objetivos_aprendizaje_modulo': 'Construir y evaluar tablas de verdad, identificar tautologías y '
                                  'contradicciones, aplicar equivalencias lógicas (De Morgan) y '
                                  'usar cuantificadores universal y existencial.',
  'errors_validated': True},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 2 — Teoría de conjuntos',
  'prerrequisitos_concepto': 'Unidad 1 (cuantificadores universal y existencial, de los que los '
                             'conjuntos son el dominio natural).',
  'errores_tipicos_concepto': 'Confunde pertenencia (∈) con inclusión (⊆): confunde elemento con '
                              'subconjunto. Comete errores en las leyes de De Morgan para '
                              'conjuntos: confunde complemento de la unión con intersección de '
                              'complementos.',
  'objetivos_aprendizaje_modulo': 'Operar conjuntos (unión, intersección, diferencia, '
                                  'complemento), representarlos con diagramas de Venn y reconocer '
                                  'los conjuntos numéricos fundamentales (ℕ, ℤ, ℚ, ℝ).',
  'errors_validated': True},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 3 — Álgebra: ecuaciones, inecuaciones y funciones',
  'prerrequisitos_concepto': 'Unidad 2 (conjuntos numéricos ℕ, ℤ, ℚ, ℝ, como dominio de las '
                             'funciones).',
  'errores_tipicos_concepto': 'Comete errores en la resolución de ecuaciones: aplica operaciones a '
                              'un solo lado sin mantener la igualdad. Confunde el dominio de una '
                              'función con su rango.',
  'objetivos_aprendizaje_modulo': 'Resolver ecuaciones e inecuaciones lineales y cuadráticas, y '
                                  'comprender el concepto de función (dominio, codominio, rango) y '
                                  'sus tipos básicos.',
  'errors_validated': True},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 4 — Estadística descriptiva',
  'prerrequisitos_concepto': 'Unidad 3 (funciones, para interpretar distribuciones como relaciones '
                             'entre variables).',
  'errores_tipicos_concepto': 'Confunde la media (promedio) con la mediana, especialmente cuando '
                              'la distribución es asimétrica. Interpreta la desviación estándar '
                              'como si fuera la distancia al valor máximo o mínimo.',
  'objetivos_aprendizaje_modulo': 'Organizar datos en tablas de frecuencia, calcular e interpretar '
                                  'medidas de tendencia central y de dispersión, y detectar '
                                  'valores atípicos.',
  'errors_validated': True},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 5 — Fundamentos de probabilidad',
  'prerrequisitos_concepto': 'Unidad 2 (teoría de conjuntos, base del espacio muestral y los '
                             'eventos) y Unidad 4 (estadística descriptiva, para conectar '
                             'frecuencia con probabilidad).',
  'errores_tipicos_concepto': 'Confunde P(A|B) con P(B|A): error clásico en probabilidad '
                              'condicional. Suma probabilidades de eventos no excluyentes sin '
                              'restar la intersección.',
  'objetivos_aprendizaje_modulo': 'Calcular probabilidades de eventos usando las reglas de suma y '
                                  'multiplicación, aplicar probabilidad condicional y el teorema '
                                  'de Bayes, y reconocer distribuciones de probabilidad básicas.',
  'errors_validated': True},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 6 — Álgebra lineal: vectores y matrices',
  'prerrequisitos_concepto': 'Unidad 3 (álgebra y sistemas de ecuaciones lineales, que se retoman '
                             'como producto matricial).',
  'errores_tipicos_concepto': 'Intenta multiplicar matrices sin verificar que las dimensiones sean '
                              'compatibles. Cree que la multiplicación de matrices es conmutativa '
                              '(AB = BA), error que genera fallas graves en implementaciones de '
                              'aprendizaje automático.',
  'objetivos_aprendizaje_modulo': 'Operar vectores y matrices (suma, producto, determinante, '
                                  'inversa), interpretar geométricamente el producto punto, y '
                                  'comprender valores y vectores propios como fundamento de PCA.',
  'errors_validated': True},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 7 — Geometría analítica y visualización matemática',
  'prerrequisitos_concepto': 'Unidad 6 (álgebra lineal, para las transformaciones geométricas como '
                             'operaciones matriciales) y Unidad 3 (funciones, para las rectas como '
                             'funciones lineales).',
  'errores_tipicos_concepto': 'confundir pendiente con intercepto al leer la ecuación de una '
                              'recta; aplicar la fórmula de distancia entre puntos olvidando la '
                              'raíz cuadrada; confundir una transformación geométrica con su '
                              'matriz asociada.',
  'objetivos_aprendizaje_modulo': 'Representar rectas y cónicas en el plano cartesiano, calcular '
                                  'distancias, e interpretar transformaciones geométricas '
                                  '(rotación, escala, reflexión) como operaciones matriciales.',
  'errors_validated': False},
 {'subject': 'Introducción a la Matemática',
  'nombre_modulo': 'Unidad 8 — Nociones de cálculo para aprendizaje automático',
  'prerrequisitos_concepto': 'Unidad 3 (funciones) y Unidad 6 (vectores, necesarios para el '
                             'concepto de gradiente).',
  'errores_tipicos_concepto': 'Confunde la pendiente de una función en un punto (derivada) con la '
                              'pendiente global de una recta. Interpreta que el mínimo ocurre '
                              'siempre donde la derivada es cero, sin verificar si es mínimo, '
                              'máximo o punto de inflexión.',
  'objetivos_aprendizaje_modulo': 'Comprender la derivada como razón de cambio, aplicar reglas '
                                  'básicas de derivación, e interpretar el gradiente y el descenso '
                                  'de gradiente como algoritmo de optimización.',
  'errors_validated': True}]


def find_unit(module_name: str) -> dict | None:
    """Unit whose name is `module_name`, ignoring case and extra spaces."""
    wanted = " ".join(module_name.lower().split())
    for unit in DIAGNOSTIC_UNITS:
        if " ".join(unit["nombre_modulo"].lower().split()) == wanted:
            return unit
    return None
