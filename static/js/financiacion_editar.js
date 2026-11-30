// Gestión Manual de Convocatorias
document.addEventListener('DOMContentLoaded', function() {

    // Inicializar Tagify para campos con tags
    const tagifyInstances = {};

    // Configuración para organismo (solo uno)
    tagifyInstances.organismo = new Tagify(document.getElementById('edit-organismo'), {
        whitelist: OPCIONES_PREDEFINIDAS.organismo,
        maxTags: 1,  // Solo un organismo
        dropdown: {
            maxItems: 20,
            classname: "tags-look",
            enabled: 0,
            closeOnSelect: true
        },
        enforceWhitelist: false,
        placeholder: "Escribe y presiona Enter..."
    });

    // Configuración para tipo_ayuda
    tagifyInstances.tipo_ayuda = new Tagify(document.getElementById('edit-tipo'), {
        whitelist: OPCIONES_PREDEFINIDAS.tipo_ayuda,
        maxTags: Infinity,
        dropdown: {
            maxItems: 20,
            classname: "tags-look",
            enabled: 0,
            closeOnSelect: false
        },
        enforceWhitelist: false,
        placeholder: "Escribe y presiona Enter..."
    });

    // Configuración para beneficiarios
    tagifyInstances.beneficiarios = new Tagify(document.getElementById('edit-beneficiarios'), {
        whitelist: OPCIONES_PREDEFINIDAS.beneficiarios,
        maxTags: Infinity,
        dropdown: {
            maxItems: 20,
            classname: "tags-look",
            enabled: 0,
            closeOnSelect: false
        },
        enforceWhitelist: false,
        placeholder: "Escribe y presiona Enter..."
    });

    // Configuración para sectores
    tagifyInstances.sectores = new Tagify(document.getElementById('edit-sectores'), {
        whitelist: OPCIONES_PREDEFINIDAS.sectores,
        maxTags: Infinity,
        dropdown: {
            maxItems: 20,
            classname: "tags-look",
            enabled: 0,
            closeOnSelect: false
        },
        enforceWhitelist: false,
        placeholder: "Escribe y presiona Enter..."
    });

    // Casilla «Todos los sectores»: añade (o quita) todos los sectores como etiquetas separadas
    (function () {
        const todos = OPCIONES_PREDEFINIDAS.sectores_todos;
        const casilla = document.getElementById('edit-sectores-todos');
        const actuales = () => new Set(tagifyInstances.sectores.value.map(t => t.value));
        const sincronizar = () => { const a = actuales(); casilla.checked = todos.every(s => a.has(s)); };
        casilla.addEventListener('change', () => {
            const a = actuales();
            if (casilla.checked) tagifyInstances.sectores.addTags(todos.filter(s => !a.has(s)));
            else tagifyInstances.sectores.removeTags(todos.filter(s => a.has(s)));   // las etiquetas propias se conservan
            sincronizar();
        });
        // Si se añaden o quitan etiquetas a mano, o se carga una convocatoria, la casilla se actualiza sola
        ['add', 'remove', 'removeAllTags'].forEach(ev => tagifyInstances.sectores.on(ev, sincronizar));
        sincronizar();
    })();

    // Configuración para tipo_proyecto
    tagifyInstances.tipo_proyecto = new Tagify(document.getElementById('edit-tipo-proyecto'), {
        whitelist: OPCIONES_PREDEFINIDAS.tipo_proyecto,
        maxTags: Infinity,
        dropdown: {
            maxItems: 20,
            classname: "tags-look",
            enabled: 0,
            closeOnSelect: false
        },
        enforceWhitelist: false,
        placeholder: "Escribe y presiona Enter..."
    });

    // Configuración para fondos europeos
    tagifyInstances.fondos = new Tagify(document.getElementById('edit-origen-fondos'), {
        whitelist: OPCIONES_PREDEFINIDAS.fondos_europeos,
        maxTags: Infinity,
        dropdown: {
            maxItems: 20,
            classname: "tags-look",
            enabled: 0,
            closeOnSelect: false
        },
        enforceWhitelist: false,
        placeholder: "Escribe y presiona Enter..."
    });

    // Event listeners
    document.getElementById('btn-buscar').addEventListener('click', buscar);
    document.getElementById('btn-nuevo').addEventListener('click', abrirNuevo);
    document.getElementById('btn-guardar').addEventListener('click', guardar);
    document.getElementById('btn-eliminar').addEventListener('click', confirmarEliminar);

    document.getElementById('search-input').addEventListener('keypress', e => {
        if (e.key === 'Enter') buscar();
    });

    // Buscar convocatorias
    async function buscar() {
        const search = document.getElementById('search-input').value;
        const organismo = document.getElementById('filter-organismo').value;
        const estado = document.getElementById('filter-estado').value;

        document.getElementById('loading').classList.remove('d-none');

        try {
            const params = new URLSearchParams();
            if (search) params.append('search', search);
            if (organismo) params.append('organismo', organismo);
            if (estado) params.append('estado', estado);

            const response = await fetch(`/api/programas-financiacion?${params}`);
            const data = await response.json();

            if (data.success) {
                const soloInteres = document.getElementById('filter-interes').checked;
                mostrarResultados(soloInteres ? data.programas.filter(p => p.interes_fade) : data.programas);
            }
        } catch (error) {
            alert('Error al buscar');
        } finally {
            document.getElementById('loading').classList.add('d-none');
        }
    }

    // Mostrar resultados
    function mostrarResultados(programas) {
        const tbody = document.getElementById('tabla-body');
        document.getElementById('total').textContent = programas.length;

        if (programas.length === 0) {
            tbody.innerHTML = '<tr><td colspan="5" class="text-center">No se encontraron resultados</td></tr>';
            return;
        }

        tbody.innerHTML = programas.map(p => {
            const nombre = p.nombre_coloquial || p.nombre || '-';
            return `
                <tr>
                    <td>${p.interes_fade ? '<i class="fas fa-star text-warning" title="Interesante para FADE"></i> ' : ''}<strong>${nombre}</strong></td>
                    <td>${p.organismo || '-'}</td>
                    <td>${p.convocatoria?.estado ? `<span class="badge bg-${getBadge(p.convocatoria.estado)}">${p.convocatoria.estado}</span>` : '-'}</td>
                    <td>${p.codigo_bdns || '-'}</td>
                    <td>
                        <button class="btn btn-sm btn-primary" onclick="editar('${p.id}')">
                            <i class="fas fa-edit"></i>
                        </button>
                        <button class="btn btn-sm btn-danger" onclick="eliminar('${p.id}', '${nombre.replace(/'/g, "\\'")}')">
                            <i class="fas fa-trash"></i>
                        </button>
                    </td>
                </tr>
            `;
        }).join('');
    }

    function getBadge(estado) {
        if (estado?.includes('Abierta')) return 'success';
        if (estado?.includes('Cierre próximo')) return 'warning';
        if (estado?.includes('Próxima apertura')) return 'info';
        if (estado?.includes('Pendiente')) return 'warning';
        if (estado?.includes('Cerrada')) return 'secondary';
        return 'secondary';
    }

    // Abrir modal nuevo
    function abrirNuevo() {
        document.getElementById('modalTitle').textContent = 'Nueva Convocatoria';
        document.getElementById('edit-id').value = '';
        limpiarFormulario();
        new bootstrap.Modal(document.getElementById('modalEditar')).show();
    }

    // Editar
    window.editar = async function(id) {
        try {
            console.log(`[DEBUG] Intentando cargar programa con ID: ${id}`);
            const response = await fetch(`/api/programa/${id}`);
            console.log(`[DEBUG] Response status: ${response.status}`);

            const data = await response.json();
            console.log('[DEBUG] Datos recibidos:', data);

            if (data.success) {
                console.log('[DEBUG] Programa cargado exitosamente:', data.programa);
                cargarDatos(data.programa);
                document.getElementById('modalTitle').textContent = 'Editar Convocatoria';
                new bootstrap.Modal(document.getElementById('modalEditar')).show();
            } else {
                console.error('[ERROR] La API retornó success=false:', data);
                alert('Error al cargar: ' + (data.error || 'Error desconocido'));
            }
        } catch (error) {
            console.error('[ERROR] Excepción al cargar programa:', error);
            console.error('[ERROR] Stack trace:', error.stack);
            alert('Error al cargar: ' + error.message);
        }
    };

    // Cargar datos en formulario
    function cargarDatos(p) {
        try {
            console.log('[DEBUG] Iniciando carga de datos en formulario:', p);

            document.getElementById('edit-id').value = p.id || '';
            // Compatibilidad: usar nombre_coloquial o nombre
            document.getElementById('edit-nombre').value = p.nombre_coloquial || p.nombre || '';
            document.getElementById('edit-nombre-oficial').value = p.nombre_oficial || '';
            document.getElementById('edit-bdns').value = p.codigo_bdns || '';
            document.getElementById('edit-ambito').value = p.ambito || '';
            document.getElementById('edit-estado').value = p.convocatoria?.estado || 'Abierta';
            document.getElementById('edit-fecha-apertura').value = p.convocatoria?.fecha_apertura || '';
            document.getElementById('edit-fecha-cierre').value = p.convocatoria?.fecha_cierre || '';
            document.getElementById('edit-resumen').value = p.resumen_breve || '';
            document.getElementById('edit-descripcion').value = p.descripcion_detallada || '';
            document.getElementById('edit-es-objeto').checked = !!p.descripcion_es_objeto;
            document.getElementById('edit-interes-fade').checked = !!p.interes_fade;
            document.getElementById('edit-comentarios').value = p.comentarios || '';

            // Asegurar que los arrays sean arrays (compatibilidad con datos antiguos)
            const toArray = (value) => {
                if (!value) return [];
                if (Array.isArray(value)) return value;
                if (typeof value === 'string') return [value];
                return [];
            };

            // Cargar organismo en Tagify (solo uno)
            tagifyInstances.organismo.removeAllTags();
            if (p.organismo) {
                tagifyInstances.organismo.addTags([p.organismo]);
            }

            // Cargar tipo_ayuda en Tagify
            const tipoAyuda = toArray(p.tipo_ayuda);
            tagifyInstances.tipo_ayuda.removeAllTags();
            tagifyInstances.tipo_ayuda.addTags(tipoAyuda);

            // Cargar tags en Tagify
            const beneficiarios = toArray(p.beneficiarios);
            const sectores = toArray(p.sectores);
            const tipo_proyecto = toArray(p.tipo_proyecto);

            tagifyInstances.beneficiarios.removeAllTags();
            tagifyInstances.beneficiarios.addTags(beneficiarios);

            tagifyInstances.sectores.removeAllTags();
            tagifyInstances.sectores.addTags(sectores);

            tagifyInstances.tipo_proyecto.removeAllTags();
            tagifyInstances.tipo_proyecto.addTags(tipo_proyecto);

            // Fondos europeos
            let fondos = toArray(p.fondos_europeos || p.origen_fondos);
            tagifyInstances.fondos.removeAllTags();
            tagifyInstances.fondos.addTags(fondos);

            // Campos sin tags (mantenemos textarea)
            document.getElementById('edit-requisitos').value = toArray(p.requisitos).join('\n');
            document.getElementById('edit-gastos-subvencionables').value = toArray(p.gastos_subvencionables).join('\n');

            document.getElementById('edit-intensidad').value = p.financiacion?.intensidad || '';
            document.getElementById('edit-presupuesto-total').value = p.financiacion?.presupuesto_total || p.financiacion?.importe_maximo || '';
            document.getElementById('edit-presupuesto-minimo').value = p.financiacion?.presupuesto_minimo || '';
            document.getElementById('edit-presupuesto-maximo').value = p.financiacion?.presupuesto_maximo || '';
            document.getElementById('edit-importe-minimo-subvencionable').value = p.financiacion?.importe_minimo_subvencionable || '';
            document.getElementById('edit-importe-maximo-subvencionable').value = p.financiacion?.importe_maximo_subvencionable || '';
            document.getElementById('edit-url-bdns').value = p.enlaces?.url_bdns || '';
            document.getElementById('edit-url-convocatoria').value = p.enlaces?.convocatoria || '';
            document.getElementById('edit-url-bases').value = p.enlaces?.bases_reguladoras || p.enlaces?.bases || '';
            document.getElementById('edit-url-extracto').value = p.enlaces?.extracto || '';

            console.log('[DEBUG] Datos cargados exitosamente en el formulario');
        } catch (error) {
            console.error('[ERROR] Error al cargar datos en formulario:', error);
            console.error('[ERROR] Stack trace:', error.stack);
            throw error; // Re-lanzar el error para que lo capture el catch superior
        }
    }

    // Limpiar formulario
    function limpiarFormulario() {
        ['edit-id', 'edit-nombre', 'edit-nombre-oficial', 'edit-bdns', 'edit-ambito',
         'edit-fecha-apertura', 'edit-fecha-cierre', 'edit-resumen', 'edit-descripcion', 'edit-comentarios',
         'edit-requisitos', 'edit-gastos-subvencionables',
         'edit-intensidad', 'edit-presupuesto-total', 'edit-presupuesto-minimo', 'edit-presupuesto-maximo',
         'edit-importe-minimo-subvencionable', 'edit-importe-maximo-subvencionable',
         'edit-url-bdns', 'edit-url-convocatoria', 'edit-url-bases', 'edit-url-extracto'].forEach(id => {
            document.getElementById(id).value = '';
        });

        // Limpiar Tagify
        tagifyInstances.organismo.removeAllTags();
        tagifyInstances.tipo_ayuda.removeAllTags();
        tagifyInstances.beneficiarios.removeAllTags();
        tagifyInstances.sectores.removeAllTags();
        tagifyInstances.tipo_proyecto.removeAllTags();
        tagifyInstances.fondos.removeAllTags();

        document.getElementById('edit-estado').value = 'Abierta';
        document.getElementById('edit-es-objeto').checked = false;
        document.getElementById('edit-interes-fade').checked = false;
    }

    // Guardar
    async function guardar() {
        const id = document.getElementById('edit-id').value;
        const datos = obtenerDatos();

        if (!datos.nombre_coloquial || !datos.organismo || !datos.tipo_ayuda || datos.tipo_ayuda.length === 0) {
            alert('Completa los campos obligatorios (nombre, organismo y tipo de ayuda)');
            return;
        }

        const btn = document.getElementById('btn-guardar');
        btn.disabled = true;
        btn.textContent = 'Guardando...';

        try {
            const enviar = (cuerpo) => fetch(id ? `/api/programa/${id}` : '/api/guardar-programa', {
                method: id ? 'PUT' : 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(cuerpo)
            });

            let response = await enviar(datos);
            let data = await response.json();

            // BDNS ya registrada: se avisa y, si la persona lo confirma, se guarda igualmente
            if (response.status === 409 && data.duplicado_id) {
                if (confirm(data.error + '\n\n¿Guardar de todos modos? (solo si es otro programa de la misma convocatoria)')) {
                    response = await enviar(Object.assign({}, datos, { forzar_duplicado: true }));
                    data = await response.json();
                }
            }

            if (data.success) {
                alert(id ? 'Actualizado' : 'Creado');
                bootstrap.Modal.getInstance(document.getElementById('modalEditar')).hide();
                buscar();
            } else {
                alert('Error: ' + data.error);
            }
        } catch (error) {
            alert('Error al guardar');
        } finally {
            btn.disabled = false;
            btn.textContent = 'Guardar';
        }
    }

    // Obtener datos del formulario
    function obtenerDatos() {
        // Obtener valores de Tagify
        const organismoTags = tagifyInstances.organismo.value;
        const organismo = organismoTags.length > 0 ? organismoTags[0].value : '';

        const tipo_ayuda = tagifyInstances.tipo_ayuda.value.map(tag => tag.value);
        const beneficiarios = tagifyInstances.beneficiarios.value.map(tag => tag.value);
        const sectores = tagifyInstances.sectores.value.map(tag => tag.value);
        const tipo_proyecto = tagifyInstances.tipo_proyecto.value.map(tag => tag.value);
        const fondos_europeos = tagifyInstances.fondos.value.map(tag => tag.value);

        // Campos sin tags
        const requisitos = document.getElementById('edit-requisitos').value
            .split('\n').map(s => s.trim()).filter(s => s);
        const gastos_subvencionables = document.getElementById('edit-gastos-subvencionables').value
            .split('\n').map(s => s.trim()).filter(s => s);

        // Obtener URLs
        const urlBdns = document.getElementById('edit-url-bdns').value.trim() || null;
        const urlConvocatoria = document.getElementById('edit-url-convocatoria').value.trim() || null;
        const urlBases = document.getElementById('edit-url-bases').value.trim() || null;
        const urlExtracto = document.getElementById('edit-url-extracto').value.trim() || null;

        const nombreColoquial = document.getElementById('edit-nombre').value;
        const nombreOficial = document.getElementById('edit-nombre-oficial').value.trim() || nombreColoquial;

        return {
            // Usar nombre_coloquial como campo principal (compatibilidad hacia atrás)
            nombre_coloquial: nombreColoquial,
            nombre: nombreColoquial,  // Mantener nombre también para compatibilidad
            nombre_oficial: nombreOficial,  // Campo separado para el nombre oficial
            codigo_bdns: document.getElementById('edit-bdns').value || null,
            organismo: organismo,
            tipo_ayuda: tipo_ayuda,  // Ahora es array
            ambito: document.getElementById('edit-ambito').value || null,
            fondos_europeos: fondos_europeos,  // Campo nuevo (array)
            comentarios: document.getElementById('edit-comentarios').value || '',  // Campo nuevo
            convocatoria: {
                estado: document.getElementById('edit-estado').value,
                fecha_apertura: document.getElementById('edit-fecha-apertura').value || null,
                fecha_cierre: document.getElementById('edit-fecha-cierre').value || null
            },
            financiacion: {
                intensidad: document.getElementById('edit-intensidad').value || null,
                presupuesto_total: document.getElementById('edit-presupuesto-total').value || null,
                presupuesto_minimo: document.getElementById('edit-presupuesto-minimo').value || null,
                presupuesto_maximo: document.getElementById('edit-presupuesto-maximo').value || null,
                importe_minimo_subvencionable: document.getElementById('edit-importe-minimo-subvencionable').value || null,  // Campo nuevo
                importe_maximo_subvencionable: document.getElementById('edit-importe-maximo-subvencionable').value || null   // Campo nuevo
            },
            tipo_proyecto: tipo_proyecto,
            resumen_breve: document.getElementById('edit-resumen').value || null,
            descripcion_detallada: document.getElementById('edit-descripcion').value || null,
            descripcion_es_objeto: document.getElementById('edit-es-objeto').checked,
            interes_fade: document.getElementById('edit-interes-fade').checked,
            beneficiarios: beneficiarios,
            sectores: sectores,
            requisitos: requisitos,
            gastos_subvencionables: gastos_subvencionables,
            enlaces: {
                url_bdns: urlBdns,
                convocatoria: urlConvocatoria,
                bases_reguladoras: urlBases,  // Campo nuevo
                bases: urlBases,  // Mantener para compatibilidad
                extracto: urlExtracto  // Campo nuevo
            }
        };
    }

    // Eliminar
    window.eliminar = function(id, nombre) {
        document.getElementById('del-id').value = id;
        document.getElementById('del-nombre').textContent = nombre;
        new bootstrap.Modal(document.getElementById('modalEliminar')).show();
    };

    // Confirmar eliminación
    async function confirmarEliminar() {
        const id = document.getElementById('del-id').value;
        const btn = document.getElementById('btn-eliminar');

        btn.disabled = true;
        btn.textContent = 'Eliminando...';

        try {
            const response = await fetch(`/api/programa/${id}`, { method: 'DELETE' });
            const data = await response.json();

            if (data.success) {
                alert('Eliminado');
                bootstrap.Modal.getInstance(document.getElementById('modalEliminar')).hide();
                buscar();
            } else {
                alert('Error: ' + data.error);
            }
        } catch (error) {
            alert('Error al eliminar');
        } finally {
            btn.disabled = false;
            btn.textContent = 'Eliminar';
        }
    }
});
