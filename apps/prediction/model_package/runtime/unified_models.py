"""One allowlisted schema and prediction entry for eight coil models, with MAE accuracy statements.

Every model version uses the same model_store format. Versions come from either the
synthetic generator (coil_models.py) or a historical Excel export (excel_training.py).
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
from datetime import datetime
try:
    from . import coil_models as core
except ImportError:
    import coil_models as core

def acp_backend():
    # Single-model packages for other coils carry only their own weights.
    if __package__:
        from .acp925_legacy import service
    else:
        from acp925_legacy import service
    return service

HERE=Path(__file__).resolve().parent
SCHEMA='coil-unified-v1'
DERIVED={'Qrx','LQK_sim','coil_area','aspect_ratio','acr_dcr_ratio'}
CATALOG=[
 ('coilX','線圈外形X','mm'),('coilY','線圈外形Y','mm'),
 ('coilX1','線圈內孔X','mm'),('coilY1','線圈內孔Y','mm'),
 ('coilR','原模型圓角參考（需依來源確認部位）','mm'),('coilR1','內圓角半徑','mm'),('coilT','線圈厚度','mm'),
 ('wireD','單絲線徑','mm'),('strands','原規格股數','count'),('turns','圈數','count'),
 ('shieldX','磁片X','mm'),('shieldY','磁片Y','mm'),('shieldT','磁片厚度','mm'),
 ('edgeWrap','包邊尺寸','mm'),('gapInput','線圈至外殼距離','mm'),
 ('leadL','引線長度','mm'),('stripL','剝線長度','mm'),('edgeX','長向每側邊距','mm'),('edgeY','寬向每側邊距','mm'),
 ('ambientTemp','環境溫度','degC'),('freq','計算工作頻率','kHz'),
 ('rxL','接收端電感L','uH'),('rxACR','交流電阻ACR','mOhm'),('rxR','直流電阻DCR','mOhm'),
 ('k_used','此模型情境耦合係數k','dimensionless'),('QTx','此模型情境發射端Q','dimensionless'),
 ('Qrx','由L、ACR與頻率計算的接收端Q','dimensionless'),('LQK_sim','k²QTxQrx','dimensionless'),
 ('coil_area','模型面積特徵（定義見計算版本）','mm2'),('aspect_ratio','外形X/Y','dimensionless'),
 ('acr_dcr_ratio','ACR/DCR','dimensionless')]
NAMES={n for n,_,_ in CATALOG}
MIN_EXCEL_ROWS=5
COMMON_WARNINGS=['缺值不補0；其他型號、版本或未訓練模型不替代。',
 '共同欄位名稱不代表相同標稱值、公差或物理敏感度；原模型前處理與權重各自保留。']
WARNINGS=['全部模型為模擬差值模型，尚未驗證實測效率。']+COMMON_WARNINGS
# data_kind recorded in metadata.json/metrics.json -> model id label and prediction kind.
KINDS={'synthetic_not_measured':('synthetic','synthetic_delta_correction','synthetic'),
       'excel_reference':('excel','reference_delta_correction','excel_reference')}
def model_id(coil,data_kind,fingerprint):
    if data_kind not in KINDS:raise ValueError('Unsupported data kind: '+str(data_kind))
    return coil.lower()+'-'+KINDS[data_kind][0]+'-delta-v1-'+fingerprint[:12]
def kind_warnings(data_kind,metrics=None):
    if data_kind=='excel_reference':
        source=(metrics or {}).get('reference_source') or '未註明'
        first=('此版本以歷史Excel的對照效率訓練（來源：'+source+'）；'+
               ('對照效率標示為實測。' if (metrics or {}).get('measured_validation') is True else '對照效率未標示為實測，結果不代表實測效率。'))
        return [first]+COMMON_WARNINGS
    return list(WARNINGS)
ACCURACY_KEYS=('mae_pp','rmse_pp','max_error_pp')
def accuracy_block(metrics):
    """A-04: the active version's own leave-one-out accuracy. Never a per-prediction error."""
    kind=metrics.get('data_kind');n=metrics.get('n');folds=metrics.get('loo_folds')
    if kind not in KINDS:raise ValueError('Unsupported metrics data kind')
    if not isinstance(n,int) or isinstance(n,bool) or n<2 or folds!=n:raise ValueError('Invalid leave-one-out metrics')
    measured=metrics.get('measured_validation')
    if not isinstance(measured,bool) or (kind=='synthetic_not_measured' and measured):raise ValueError('Invalid measured_validation flag')
    parts={}
    for out,key in (('ai_corrected','xgboost_delta'),('formula_only','formula')):
        row={}
        for k in ACCURACY_KEYS:
            v=metrics[key][k]
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:raise ValueError('Invalid accuracy metric '+key+'.'+k)
            row[k]=float(v)
        parts[out]=row
    ai=parts['ai_corrected'];formula=parts['formula_only']
    figures='平均絕對誤差 MAE %.3f 百分點（pp），最大誤差 %.3f pp；只用物理公式時 MAE 為 %.3f pp。'%(ai['mae_pp'],ai['max_error_pp'],formula['mae_pp'])
    tail='MAE 是模型整體的驗證成績，不是本次預測的誤差，也不是信賴區間。'
    if kind=='synthetic_not_measured':
        source='合成資料（理論公式加上假設的額外交流損耗與雜訊）'
        statement=('精度聲明：AI 修正值以 %d 筆合成資料留一驗證（LOO），'%n+figures+
                   '合成資料不是實測，本模型尚未以實測效率驗證，實際誤差可能大很多。'+tail)
    else:
        source=metrics.get('reference_source') or '未註明'
        statement=('精度聲明：AI 修正值以 %d 筆歷史對照效率留一驗證（LOO），'%n+figures+'對照效率來源：'+source+'。'+
                   ('對照效率為實測值。' if measured else '對照效率未標示為實測，分數只代表這批對照資料，不代表實測精度。'))
        filled=metrics.get('filled_from_profile') or {}
        if filled:
            statement+='訓練資料缺少 '+'、'.join(sorted(filled))+'，已以規格名目值補入，可能影響準確度。'
        statement+=tail
    return {'metric':'mean_absolute_error','unit':'pp','validation_method':'leave_one_out','n':n,'loo_folds':folds,
            'data_kind':kind,'reference_source':source,'measured_validation':measured,'per_prediction_error_available':False,
            'ai_corrected':ai,'formula_only':formula,'statement_zh':statement}
def strict_read(path):
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:raise ValueError('Duplicate JSON key: '+k)
            d[k]=v
        return d
    def invalid(v):raise ValueError('Non-finite JSON: '+v)
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),object_pairs_hook=pairs,parse_constant=invalid)
def atomic_write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False,suffix='.tmp') as f:
        json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);name=f.name
    Path(name).replace(path)

class Gateway:
    def __init__(self,root=HERE):self.root=Path(root).resolve()
    def registry(self):
        registry=strict_read(self.root/'model_registry.json')
        if registry['schema_version']!=SCHEMA:raise ValueError('Unsupported registry schema')
        return registry
    def entry(self,coil):
        if not isinstance(coil,str) or coil not in self.registry()['models']:raise ValueError('Unknown coil model')
        return self.registry()['models'][coil]
    def bound_folder(self,coil):
        entry=self.entry(coil);binding=entry.get('binding')
        if not binding:
            if entry['active_model_id']:raise ValueError('Active version has no model binding')
            return None
        if set(binding)!={'path','files'}:raise ValueError('Invalid binding')
        folder=(self.root/binding['path']).resolve();allowed=(self.root/'model_store'/coil).resolve()
        if not folder.is_relative_to(allowed):raise ValueError('Binding path outside coil store')
        if set(binding['files'])!={'model.json','metadata.json','profile.json','metrics.json','prediction_input.example.json'}:raise ValueError('Incomplete model binding')
        for name,digest in binding['files'].items():
            if core.sha(folder/name)!=digest:raise ValueError('Registered model integrity failure: '+name)
        meta=strict_read(folder/'metadata.json');p=strict_read(folder/'profile.json')
        if meta['coil_model']!=coil or p['coil_model']!=coil:raise ValueError('Registered coil identity mismatch')
        if meta['features']!=core.feature_names(p):raise ValueError('Feature order mismatch')
        fingerprint=hashlib.sha256((binding['files']['model.json']+binding['files']['profile.json']+binding['files']['metadata.json']).encode()).hexdigest()
        if entry['active_model_id']!=model_id(coil,meta.get('data_kind'),fingerprint):raise ValueError('Active version identity mismatch')
        return folder
    def list_models(self):
        result=[]
        for coil,entry in self.registry()['models'].items():
            embedded=entry['kind']=='embedded_acp925'
            status='ready' if embedded else 'untrained'
            if not embedded and entry['active_model_id']:
                try:status='ready' if self.bound_folder(coil) else 'model_integrity_error'
                except (ValueError,OSError,KeyError):status='model_integrity_error'
            result.append({'coil_model':coil,'model_id':entry['active_model_id'],'model_status':status,'actual_efficiency_validated':False})
        return result
    def accuracy(self,coil):
        folder=self.bound_folder(coil)
        if folder is None:return None
        metrics=strict_read(folder/'metrics.json');meta=strict_read(folder/'metadata.json')
        if metrics.get('coil_model')!=coil or metrics.get('data_kind')!=meta.get('data_kind'):raise ValueError('Metrics identity mismatch')
        return accuracy_block(metrics)
    def describe(self,coil):
        entry=self.entry(coil);embedded=entry['kind']=='embedded_acp925';ready=embedded;model_id=entry['active_model_id'];example={};details={}
        if embedded:
            acp = acp_backend()
            old=acp.describe();required={r['name'] for r in old['required_inputs']};used=required|{'Qrx','LQK_sim','coil_area','aspect_ratio'}
            details={r['name']:dict(r) for r in old['required_inputs']};example=old['example_inputs'];assumptions=old['warnings']
            preprocessing='acp925-original-rounded-area-26-v1'
            model_sha=old['model_sha256'];accuracy=None;data_kind=None
        else:
            folder=self.bound_folder(coil)
            ready=folder is not None
            p=strict_read((folder if ready else self.root/'profiles')/('profile.json' if ready else coil+'.json'))
            used=set(core.feature_names(p));required=used-DERIVED;g=core.nominal_geometry(p)
            for n in required:
                if n in p['geometry']:
                    item=p['geometry'][n];fixed=item['value'] if not item['sample'] else None
                    details[n]={'fixed_value':fixed,'lower':item['lower'],'upper':item['upper'],'source_kind':item['kind'],'source':item['source']}
                elif n in ['freq','k_used','QTx']:
                    fixed={'freq':p['simulation']['frequency_kHz'],'k_used':p['simulation']['k'],'QTx':p['simulation']['QTx']}[n]
                    details[n]={'fixed_value':fixed,'source_kind':'configured_research_assumption'}
                else:
                    key={'rxL':'L','rxACR':'ACR','rxR':'DCR'}[n]
                    details[n]={'fixed_value':None,'lower':p['electrical'][key+'_lower'],'upper':p['electrical'][key+'_upper'],
                                'source_kind':'required_numeric_input_not_imputed'}
            example_path=self.root/'runs/initial-spec-v1'/coil/'prediction_input.example.json'
            if example_path.exists() and not ready:
                row=strict_read(example_path)['features'];example={k:row[k] for k in required}
            if ready:
                # A registered example is optional and never a fallback for real requests.
                meta=strict_read(folder/'metadata.json');model_sha=meta['model_sha256']
                row=strict_read(folder/'prediction_input.example.json')['features'];example={k:row[k] for k in required}
            else:model_sha=None
            assumptions=p['assumptions']+p['limitations']
            preprocessing='seven-coil-rectangular-proxy-v1'
            accuracy=self.accuracy(coil) if ready else None
            data_kind=strict_read(folder/'metadata.json')['data_kind'] if ready else None
        fields=[]
        for n,label,unit in CATALOG:
            status='derived' if n in used & DERIVED else ('required' if n in required else 'not_used_or_missing_source')
            row={'name':n,'label':label,'unit':unit,'required':n in required,'used_by_model':n in used,'status':status,'fixed_value':None,
              'note':'由明確公式計算，不是補假數值。' if status=='derived' else ('此型號未使用／未有可核對來源，不送入模型。' if n not in used else '')}
            row.update(details.get(n,{}));fields.append(row)
        return {'schema_version':SCHEMA,'coil_model':coil,'model_id':model_id,'model_version':model_id,'model_sha256':model_sha,
          'model_status':'ready' if ready else 'untrained','field_catalog':fields,
          'required_inputs':[r for r in fields if r['required']],'derived_fields':[r['name'] for r in fields if r['status']=='derived'],
          'missing_source_or_unused_fields':[r['name'] for r in fields if not r['used_by_model']],
          'example_inputs':example,'example_kind':'synthetic_not_measured' if example else None,'data_kind':data_kind,
          'preprocessing_version':preprocessing,'area_definition':'coilX*coilY-(4-pi)*coilR^2' if embedded else 'coilX*coilY',
          'warnings':kind_warnings(data_kind,accuracy),'assumptions':assumptions,'accuracy':accuracy,'actual_efficiency_validated':False}
    def predict(self,data):
        base={'schema_version':SCHEMA,'status':'error','model_status':'invalid_request','request_id':None,'coil_model':None,
              'model_id':None,'model_version':None,'prediction_kind':'synthetic','actual_efficiency_validated':False,
              'coil_physics_efficiency_pct':None,'coil_correction_pp':None,'coil_predicted_efficiency_pct':None,
              'coil_predicted_efficiency_ratio':None,'accuracy':None,'warnings':list(WARNINGS)}
        def fail(code,message,**kwargs):return dict(base,model_status=code,message=message,**kwargs)
        if not isinstance(data,dict) or set(data)-{'request_id','coil_model','model_id','inputs'}:return fail('invalid_request','未知請求欄位。')
        rid=data.get('request_id')
        if not isinstance(rid,str) or not rid.strip() or len(rid)>128:return fail('invalid_request','request_id必須為1–128字元。')
        base['request_id']=rid;coil=data.get('coil_model');base['coil_model']=coil
        try:self.entry(coil)
        except ValueError:return fail('unsupported_coil_model','未知型號，不選用預設模型。')
        try:schema=self.describe(coil)
        except (ValueError,OSError,KeyError):return fail('model_integrity_error','此型號模型或設定檢查失敗，沒有改用其他模型。')
        base.update(model_id=schema['model_id'],model_version=schema['model_id'],warnings=list(schema['warnings']))
        if schema['data_kind'] in KINDS:base['prediction_kind']=KINDS[schema['data_kind']][2]
        if data.get('model_id') is not None and data['model_id']!=schema['model_id']:
            return fail('unsupported_model_version','指定版本不屬於此型號的已登錄模型。')
        values=data.get('inputs')
        if not isinstance(values,dict):return fail('invalid_input','inputs須為欄位物件。')
        if set(values)-NAMES:return fail('unknown_features','未知欄位或模型路徑不能作輸入。',unknown=sorted(set(values)-NAMES))
        missing=[r['name'] for r in schema['required_inputs'] if values.get(r['name']) is None]
        base['missing']=missing;base['missing_source_or_unused_fields']=schema['missing_source_or_unused_fields']
        base['raw_input_snapshot']=dict(values)
        if schema['model_status']!='ready':return fail('untrained','此型號尚未登錄已訓練模型，沒有改用ACP925。',missing=missing)
        if missing:return fail('missing_features','缺少必要資料，沒有補0或其他型號數值。',missing=missing)
        try:
            for n,v in values.items():
                if v is not None:core.number(v,n)
            raw={r['name']:values[r['name']] for r in schema['required_inputs']}
            for row in schema['required_inputs']:
                if row['fixed_value'] is not None and not math.isclose(raw[row['name']],row['fixed_value'],rel_tol=0,abs_tol=1e-10):
                    return fail('invalid_input',row['name']+'與此模型固定情境不符，沒有自動改回預設。')
            ignored=[n for n,v in values.items() if v is not None and n in schema['missing_source_or_unused_fields']]
            if self.entry(coil)['kind']=='embedded_acp925':
                acp = acp_backend()
                result=acp.predict_request({'request_id':rid,'coil_model':coil,'model_id':acp.MODEL_VERSION,'inputs':raw})
                # Check supplied derived observations separately; they never overwrite model preprocessing.
                if result['status']=='success':
                    for n in schema['derived_fields']:
                        if values.get(n) is not None and not math.isclose(values[n],result['model_input_snapshot'][n],rel_tol=1e-9,abs_tol=1e-9):
                            return fail('inconsistent_derived_feature',n+'與L/ACR/尺寸等原始輸入不一致。')
                return dict(result,schema_version=SCHEMA,coil_model=coil,model_id=schema['model_id'],raw_input_snapshot=dict(values),
                    missing_source_or_unused_fields=schema['missing_source_or_unused_fields'],ignored_input_fields=ignored,
                    preprocessing_version=schema['preprocessing_version'])
            folder=self.bound_folder(coil);p=strict_read(folder/'profile.json')
            if min(raw['rxL'],raw['rxACR'])<=0:return fail('invalid_input','L與ACR須為正。')
            features=core.derived(raw,raw['rxL'],raw['rxACR'],p,raw.get('rxR'))
            for n in schema['derived_fields']:
                if values.get(n) is not None and not math.isclose(values[n],features[n],rel_tol=1e-9,abs_tol=1e-9):
                    return fail('inconsistent_derived_feature',n+'與原始輸入不一致。')
            features={n:features[n] for n in core.feature_names(p)}
            result=core.predict(folder,{'coil_model':coil,'features':features})
            physics=result['formula_efficiency_percent'];delta=result['predicted_delta_pp'];pred=result['corrected_efficiency_percent']
            return dict(base,status='success',model_status=KINDS[schema['data_kind']][1],accuracy=schema['accuracy'],coil_physics_efficiency_pct=physics,
              coil_correction_pp=delta,coil_predicted_efficiency_pct=pred,coil_predicted_efficiency_ratio=pred/100,
              coil_physics_efficiency_ratio=physics/100,coil_correction_ratio=delta/100,
              model_input_snapshot=features,derived_features={n:features[n] for n in schema['derived_fields']},ignored_input_fields=ignored,
              outside_configured_ranges=result['outside_configured_ranges'],
              outside_specification_ranges=result['outside_specification_ranges'],
              outside_training_feature_ranges=result['outside_training_feature_ranges'],preprocessing_version=schema['preprocessing_version'])
        except (ValueError,KeyError,TypeError,ArithmeticError) as e:return fail('invalid_input',str(e))
        except (RuntimeError,ImportError,OSError):return fail('runtime_error','模型環境不可用；沒有改用其他模型。')
    def register_run(self,folder):
        folder=Path(folder).resolve();meta=strict_read(folder/'metadata.json');p=strict_read(folder/'profile.json');metrics=strict_read(folder/'metrics.json')
        coil=meta['coil_model'];entry=self.entry(coil);kind=meta.get('data_kind')
        if entry['kind']!='independent_delta':raise ValueError('This importer cannot overwrite an embedded model')
        if p['coil_model']!=coil or metrics['coil_model']!=coil or p['version']!=meta['version']:raise ValueError('Training identity mismatch')
        if kind!=metrics.get('data_kind'):raise ValueError('Metadata and metrics disagree on data kind')
        if meta['features']!=core.feature_names(p) or not set(meta['features'])<=NAMES:raise ValueError('Unsupported feature schema')
        accuracy_block(metrics)
        if kind=='synthetic_not_measured':
            data_file,expected,minimum='synthetic_data.json',100,100
        elif kind=='excel_reference':
            data_file,expected,minimum='training_data.json',None,MIN_EXCEL_ROWS
        else:raise ValueError('Unsupported data kind')
        for name,key in [('profile.json','profile_sha256'),('model.json','model_sha256'),(data_file,'data_sha256')]:
            if core.sha(folder/name)!=meta[key]:raise ValueError('Training artifact hash mismatch: '+name)
        rows=strict_read(folder/data_file);ids={r['sample_id'] for r in rows};folds=strict_read(folder/'loo_folds.json');n=len(rows)
        if n<minimum or (expected is not None and n!=expected) or len(ids)!=n or len(folds)!=n or metrics['n']!=n or metrics['loo_folds']!=n:
            raise ValueError('Invalid row/fold count')
        if kind=='synthetic_not_measured':
            if any(r['coil_model']!=coil or r['measured_efficiency_percent'] is not None or r['data_kind']!='synthetic_not_measured' for r in rows):raise ValueError('Mixed coil/data origin')
        elif any(r['coil_model']!=coil or r['data_kind']!='excel_reference' for r in rows):raise ValueError('Mixed coil/data origin')
        if {f['test_id'] for f in folds}!=ids or any(len(f['train_ids'])!=n-1 or set(f['train_ids'])!=ids-{f['test_id']} for f in folds):raise ValueError('LOO leakage or incomplete folds')
        fingerprint=hashlib.sha256((core.sha(folder/'model.json')+core.sha(folder/'profile.json')+core.sha(folder/'metadata.json')).encode()).hexdigest()
        # Short version folder (same as the shipped versions) keeps Windows paths below MAX_PATH.
        destination=self.root/'model_store'/coil/fingerprint[:12]
        destination.mkdir(parents=True,exist_ok=True)
        files={}
        for name in ['model.json','metadata.json','profile.json','metrics.json','prediction_input.example.json']:
            digest=core.sha(folder/name)
            if (destination/name).exists() and core.sha(destination/name)!=digest:raise ValueError('Immutable model version collision')
            shutil.copy2(folder/name,destination/name);files[name]=digest
        # Verify load/prediction before making the new version active.
        payload=strict_read(folder/'prediction_input.example.json')
        core.predict(destination,payload)
        registry=self.registry();registry['models'][coil].update(active_model_id=model_id(coil,kind,fingerprint),
          binding={'path':destination.relative_to(self.root).as_posix(),'files':files})
        atomic_write(self.root/'model_registry.json',registry)
        return registry['models'][coil]['active_model_id']
    def versions(self,coil):
        """Every stored version of one coil (newest first), with its MAE; the active one is marked."""
        entry=self.entry(coil);store=self.root/'model_store'/coil;rows=[]
        for folder in sorted(store.iterdir() if store.is_dir() else [],key=lambda f:f.stat().st_mtime,reverse=True):
            if not folder.is_dir():continue
            try:
                meta=strict_read(folder/'metadata.json');metrics=strict_read(folder/'metrics.json')
                fingerprint=hashlib.sha256((core.sha(folder/'model.json')+core.sha(folder/'profile.json')+core.sha(folder/'metadata.json')).encode()).hexdigest()
                mid=model_id(coil,meta['data_kind'],fingerprint);acc=accuracy_block(metrics)
                rows.append({'version':folder.name,'model_id':mid,'active':mid==entry['active_model_id'],'data_kind':meta['data_kind'],
                  'n':acc['n'],'reference_source':acc['reference_source'],'ai_mae_pp':acc['ai_corrected']['mae_pp'],'formula_mae_pp':acc['formula_only']['mae_pp']})
            except (ValueError,OSError,KeyError) as error:
                rows.append({'version':folder.name,'model_id':None,'active':False,'error':str(error)})
        return rows
    def activate(self,coil,version):
        """Switch the active version to one already stored under model_store/<coil>/<version>."""
        entry=self.entry(coil)
        if entry['kind']!='independent_delta':raise ValueError('Only independent models can be switched')
        if not isinstance(version,str) or not version or any(c not in '0123456789abcdef' for c in version):raise ValueError('Invalid version folder name')
        folder=(self.root/'model_store'/coil/version).resolve()
        if not folder.is_dir() or not folder.is_relative_to((self.root/'model_store'/coil).resolve()):raise ValueError('Version not found: '+version)
        names=['model.json','metadata.json','profile.json','metrics.json','prediction_input.example.json']
        files={name:core.sha(folder/name) for name in names}
        meta=strict_read(folder/'metadata.json');p=strict_read(folder/'profile.json');metrics=strict_read(folder/'metrics.json')
        if meta['coil_model']!=coil or p['coil_model']!=coil or metrics['coil_model']!=coil:raise ValueError('Coil identity mismatch')
        if files['model.json']!=meta['model_sha256'] or files['profile.json']!=meta['profile_sha256']:raise ValueError('Stored version integrity failure')
        accuracy_block(metrics);core.predict(folder,strict_read(folder/'prediction_input.example.json'))
        fingerprint=hashlib.sha256((files['model.json']+files['profile.json']+files['metadata.json']).encode()).hexdigest()
        registry=self.registry();registry['models'][coil].update(active_model_id=model_id(coil,meta['data_kind'],fingerprint),
          binding={'path':folder.relative_to(self.root.resolve()).as_posix(),'files':files})
        atomic_write(self.root/'model_registry.json',registry)
        return registry['models'][coil]['active_model_id']

def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('list')
    s=sub.add_parser('schema');s.add_argument('--coil',required=True);s.add_argument('--output')
    s=sub.add_parser('predict');s.add_argument('--input',required=True);s.add_argument('--output',required=True)
    s=sub.add_parser('register');s.add_argument('--folder',required=True)
    s=sub.add_parser('train');s.add_argument('--coil',default='all');s.add_argument('--run-id',default=datetime.now().strftime('%Y%m%d-%H%M%S'));s.add_argument('--accept-assumptions',action='store_true')
    s=sub.add_parser('sync-platform');s.add_argument('--platform-dir',required=True)
    args=parser.parse_args();gateway=Gateway()
    if args.action=='list':result={'schema_version':SCHEMA,'models':gateway.list_models()}
    elif args.action=='schema':result=gateway.describe(args.coil)
    elif args.action=='predict':result=gateway.predict(strict_read(args.input))
    elif args.action=='register':result={'model_id':gateway.register_run(args.folder)}
    elif args.action=='train':
        if not args.accept_assumptions:raise ValueError('Review profiles, then pass --accept-assumptions')
        if not args.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in args.run_id):raise ValueError('Invalid run ID')
        coils=core.read(HERE/'registry.json')['coil_models'] if args.coil=='all' else [args.coil]
        for coil in coils:
            if gateway.entry(coil)['kind']!='independent_delta':raise ValueError(coil+' uses an embedded model; this command trains only independent candidates')
            core.profile(coil)
        result={'training':[]}
        for coil in coils:
            folder=core.generate(coil,HERE/'runs'/args.run_id);result['training'].append(core.train(folder))
    else:
        platform=Path(args.platform_dir).resolve();target=platform/'apps/main/prediction/multi_runtime'
        if not (platform/'manage.py').is_file() or not (platform/'apps/main/prediction/multi_views.py').is_file():raise ValueError('Use the updated multi-coil platform, not a legacy installation')
        deploy_runtime(target);result={'synced':str(target),'models':gateway.list_models()}
    if getattr(args,'output',None):atomic_write(args.output,result)
    else:print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result.get('status')!='error' else 2

def deploy_runtime(target):
    gateway = Gateway()
    if any(row['model_status']=='model_integrity_error' for row in gateway.list_models()):
        raise ValueError('Cannot synchronize a registry containing damaged models')
    target=Path(target);target.mkdir(parents=True,exist_ok=True)
    for name in ['unified_models.py','coil_models.py','registry.json','model_parameters.json']:
        shutil.copy2(HERE/name,target/name)
    (target/'__init__.py').write_text('',encoding='utf-8')
    for name in ['profiles','acp925_legacy']:
        if (HERE/name).exists():shutil.copytree(HERE/name,target/name,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__'))
    registry = gateway.registry()
    for coil, entry in registry['models'].items():
        if entry['kind'] != 'independent_delta' or not entry['active_model_id']:
            continue
        source = gateway.bound_folder(coil)
        # The short version ID keeps deployed Windows paths below MAX_PATH.
        relative = Path('model_store') / coil / entry['active_model_id'].rsplit('-', 1)[1]
        destination = target / relative
        destination.mkdir(parents=True, exist_ok=True)
        for name, digest in entry['binding']['files'].items():
            output = destination / name
            if output.exists() and core.sha(output) != digest:
                raise ValueError('Deployed model version collision')
            shutil.copy2(source / name, output)
            if core.sha(output) != digest:
                raise ValueError('Deployed model verification failed')
        entry['binding']['path'] = relative.as_posix()
    # Activate only after every referenced artifact has been copied and verified.
    atomic_write(target / 'model_registry.json', registry)

def get_schema(coil_model):return Gateway().describe(coil_model)
def predict(request):return Gateway().predict(request)

if __name__=='__main__':
    try:sys.exit(main())
    except (ValueError,OSError,KeyError,RuntimeError) as e:print('ERROR:',e,file=sys.stderr);sys.exit(1)
