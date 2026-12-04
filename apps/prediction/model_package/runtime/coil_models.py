"""Independent synthetic coil delta models. No measured efficiency is synthesized."""
import argparse
import csv
import hashlib
import html
import json
import math
from pathlib import Path
import random
import sys
from datetime import datetime

HERE=Path(__file__).resolve().parent
def read(path): return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def write(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def csvout(path,rows):
    with Path(path).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def number(x,name):
    if isinstance(x,bool) or not isinstance(x,(float,int)) or not math.isfinite(x):
        raise ValueError(name+' must be finite numeric data')
    return float(x)
def profile(coil):
    if coil not in read(HERE/'registry.json')['coil_models']:raise ValueError('Unknown coil model: '+coil)
    return read(HERE/'profiles'/f'{coil}.json')
def efficiency(k,qtx,qrx):
    k,qtx,qrx=[number(x,n) for x,n in [(k,'k'),(qtx,'QTx'),(qrx,'Qrx')]]
    if not 0<=k<=1 or min(qtx,qrx)<=0:raise ValueError('Invalid k/Q')
    z=k*k*qtx*qrx
    return 100*z/(1+math.sqrt(1+z))**2
def geometry_metrics(g):
    # Rectangular equivalent proxy, not a field solution. Missing inner sizes stay missing.
    x,y=g['coilX'],g['coilY']
    if min(x,y)<=0:raise ValueError('Nonpositive outer size')
    if 'coilX1' in g and 'coilY1' in g:
        if not 0<g['coilX1']<x or not 0<g['coilY1']<y:raise ValueError('Inner size exceeds outer size')
        x,y=(x+g['coilX1'])/2,(y+g['coilY1'])/2
    return x*y,2*(x+y)
def nominal_geometry(p):return {k:v['value'] for k,v in p['geometry'].items() if v['value'] is not None}
def feature_names(p):
    names=list(nominal_geometry(p))+['rxL','rxACR','Qrx','k_used','QTx','freq','coil_area','aspect_ratio','LQK_sim']
    if p['electrical']['DCR_nominal_mOhm'] is not None:names+=['rxR','acr_dcr_ratio']
    return names
def derived(g,L,R,p,D=None):
    s=p['simulation'];q=2*math.pi*s['frequency_kHz']*L/R
    v={**g,'rxL':L,'rxACR':R,'Qrx':q,'k_used':s['k'],'QTx':s['QTx'],'freq':s['frequency_kHz'],
       'coil_area':g['coilX']*g['coilY'],'aspect_ratio':g['coilX']/g['coilY'],'LQK_sim':s['k']**2*s['QTx']*q}
    if D is not None:v.update(rxR=D,acr_dcr_ratio=R/D)
    return v
def within(x,lo,hi):return (lo is None or x>=lo-1e-10) and (hi is None or x<=hi+1e-10)
def valid_electrical(v,p):
    e=p['electrical']
    return (min(v['rxL'],v['rxACR'],v['Qrx'])>0 and
      within(v['rxL'],e['L_lower'],e['L_upper']) and within(v['rxACR'],e['ACR_lower'],e['ACR_upper']) and
      within(v['Qrx'],e['Q_lower'],e['Q_upper']) and
      ('rxR' not in v or (0<v['rxR']<=v['rxACR'] and within(v['rxR'],e['DCR_lower'],e['DCR_upper']))))
def generate_rows(p,n=100,seed=None):
    if n<3:raise ValueError('At least three samples required')
    s=p['simulation'];e=p['electrical'];rng=random.Random(s['seed'] if seed is None else seed)
    g0=nominal_geometry(p);a0,per0=geometry_metrics(g0);rows=[];attempts=0
    while len(rows)<n:
        attempts+=1
        if attempts>n*1000:raise ValueError('Cannot satisfy constraints; review profile assumptions')
        g={k:(rng.uniform(v['lower'],v['upper']) if v['sample'] else v['value']) for k,v in p['geometry'].items() if v['value'] is not None}
        try:a,per=geometry_metrics(g)
        except ValueError:continue
        # Authorized local approximations plus explicitly assumed residual manufacturing variation.
        L=e['L0_uH']*(a/a0)/(per/per0)*(1+rng.uniform(-s['L_intrinsic_half_width_fraction'],s['L_intrinsic_half_width_fraction']))
        wire=(g0.get('wireD',1)/g.get('wireD',1))**2
        R=e['ACR0_mOhm']*(per/per0)*wire*(1+rng.uniform(-s['ACR_intrinsic_half_width_fraction'],s['ACR_intrinsic_half_width_fraction']))
        D=e['DCR_nominal_mOhm']
        if D is not None:D=D*(per/per0)*wire
        v=derived(g,L,R,p,D)
        if not valid_electrical(v,p):continue
        formula=efficiency(v['k_used'],v['QTx'],v['Qrx'])
        rho=max(s['extra_loss_bounds'][0],min(s['extra_loss_bounds'][1],s['extra_loss_base']+
            s['relative_L_coefficient']*(L/e['L0_uH']-1)+s['relative_ACR_coefficient']*(R/e['ACR0_mOhm']-1)))
        clean=efficiency(v['k_used'],v['QTx'],v['Qrx']/(1+rho))
        noise=rng.uniform(-s['noise_half_width_pp'],s['noise_half_width_pp']);ref=clean+noise
        if not 0<=ref<=100:continue
        rows.append({'sample_id':p['coil_model']+f'-SIM-{len(rows)+1:03d}','coil_model':p['coil_model'],**v,
          'formula_efficiency_percent':formula,'synthetic_reference_efficiency_percent':ref,'delta_synthetic_pp':ref-formula,
          'assumed_extra_ACR_fraction':rho,'synthetic_noise_pp':noise,'measured_efficiency_percent':None,
          'data_kind':'synthetic_not_measured'})
    return rows,attempts
def generate(coil,out,n=100):
    p=profile(coil);folder=Path(out)/coil
    if folder.exists():raise FileExistsError('Preserve previous run: '+str(folder))
    rows,attempts=generate_rows(p,n);folder.mkdir(parents=True)
    write(folder/'profile.json',p);write(folder/'synthetic_data.json',rows);csvout(folder/'synthetic_data.csv',rows)
    write(folder/'generation_audit.json',{'coil_model':coil,'samples':n,'attempts':attempts,'rejected':attempts-n,'seed':p['simulation']['seed'],
        'measured_efficiency_rows':0,'sampling':'bounded uniform per declared dimension, reject invalid geometry and electrical limits',
        'profile_sha256':sha(folder/'profile.json'),'data_sha256':sha(folder/'synthetic_data.json'),'generator_sha256':sha(__file__),'feature_names':feature_names(p)})
    write(folder/'prediction_input.example.json',{'coil_model':coil,'features':{k:rows[0][k] for k in feature_names(p)}})
    return folder
def metrics(y,p):
    errs=[float(b-a) for a,b in zip(y,p)];mean=sum(y)/len(y);ss=sum((a-mean)**2 for a in y)
    return {'mae_pp':sum(abs(x) for x in errs)/len(errs),'rmse_pp':math.sqrt(sum(x*x for x in errs)/len(errs)),
       'max_error_pp':max(abs(x) for x in errs),'r2':1-sum(x*x for x in errs)/ss if ss else None}
def dependencies():
    try:
        import numpy as np
        from xgboost import XGBRegressor
    except ImportError as exc:raise RuntimeError('Run setup.cmd first, or install requirements.txt in your virtual environment') from exc
    return np,XGBRegressor
def train(folder,estimators=None,plots=True):
    folder=Path(folder);p=read(folder/'profile.json');rows=read(folder/'synthetic_data.json');audit=read(folder/'generation_audit.json')
    if (folder/'model.json').exists():raise FileExistsError('Trained run already exists')
    if sha(folder/'profile.json')!=audit['profile_sha256']:raise ValueError('Profile changed after data generation')
    if sha(folder/'synthetic_data.json')!=audit['data_sha256']:raise ValueError('Synthetic data changed after generation; regenerate a new run')
    names=feature_names(p);np,Reg=dependencies();n=len(rows)
    for row in rows:
        if row['coil_model']!=p['coil_model'] or row['data_kind']!='synthetic_not_measured' or row['measured_efficiency_percent'] is not None:
            raise ValueError('Mixed coil or mislabeled data')
        validate_input({'coil_model':p['coil_model'],'features':{k:row[k] for k in names}},p,check_limits=False)
    params=read(HERE/'model_parameters.json')
    if estimators is not None:params['n_estimators']=estimators
    X=np.array([[r[k] for k in names] for r in rows],dtype=float)
    base=np.array([r['formula_efficiency_percent'] for r in rows]);ref=np.array([r['synthetic_reference_efficiency_percent'] for r in rows]);d=ref-base
    pred=[];folds=[]
    for i in range(n):
        tr=[j for j in range(n) if j!=i];offset=float(d[tr].mean());m=Reg(**params,n_jobs=1);m.fit(X[tr],d[tr]-offset)
        dp=float(m.predict(X[i:i+1])[0])+offset
        pred.append({'sample_id':rows[i]['sample_id'],'formula':float(base[i]),'synthetic_reference':float(ref[i]),'delta_reference':float(d[i]),
          'delta_prediction':dp,'xgboost_corrected':float(base[i])+dp,'mean_delta_corrected':float(base[i])+offset,
          'train_fold_mean_delta':offset,'measured_efficiency_percent':None})
        folds.append({'test_id':rows[i]['sample_id'],'train_ids':[rows[j]['sample_id'] for j in tr]})
        if (i+1)%25==0:print(p['coil_model'],f'LOO {i+1}/{n}',flush=True)
    offset=float(d.mean());final=Reg(**params,n_jobs=1);final.fit(X,d-offset);final.save_model(folder/'model.json')
    loaded=Reg();loaded.load_model(folder/'model.json');assert np.array_equal(final.predict(X),loaded.predict(X))
    result={'coil_model':p['coil_model'],'n':n,'loo_folds':n,'data_kind':'synthetic_not_measured','measured_validation':False,
       'formula':metrics(ref.tolist(),base.tolist()),'mean_delta':metrics(ref.tolist(),[r['mean_delta_corrected'] for r in pred]),
       'xgboost_delta':metrics(ref.tolist(),[r['xgboost_corrected'] for r in pred]),'parameters':params,
       'note':'Hyperparameters inherited from ACP925; not tuned on these LOO labels. Final100 fit is not a test score.'}
    importance=[{'feature':k,'gain_fraction':float(v)} for k,v in zip(names,final.feature_importances_)]
    write(folder/'metrics.json',result);write(folder/'loo_folds.json',folds);csvout(folder/'loo_predictions.csv',pred);csvout(folder/'feature_importance.csv',importance)
    write(folder/'metadata.json',{'coil_model':p['coil_model'],'version':p['version'],'features':names,'offset':offset,
       'profile_sha256':sha(folder/'profile.json'),'data_sha256':sha(folder/'synthetic_data.json'),'model_sha256':sha(folder/'model.json'),
       'limits':{k:[float(X[:,j].min()),float(X[:,j].max())] for j,k in enumerate(names)},'data_kind':'synthetic_not_measured'})
    if plots:make_report(folder,p,pred,importance,result)
    # Only the normal completed 100-row run activates a production candidate.
    # Verification runs with an explicit estimator override stay isolated.
    if n==100 and estimators is None:
        try:
            from .unified_models import Gateway
        except ImportError:
            from unified_models import Gateway
        result['registered_model_id']=Gateway().register_run(folder)
    return result
def validate_input(payload,p,*,check_limits=True):
    if payload.get('coil_model')!=p['coil_model']:raise ValueError('Coil model mismatch')
    v=payload.get('features',{});names=feature_names(p)
    if set(v)!=set(names):raise ValueError('Missing or unknown features: '+str(set(v)^set(names)))
    v={k:number(x,k) for k,x in v.items()};geometry_metrics(v)
    if min(v['rxL'],v['rxACR'],v['Qrx'])<=0 or ('rxR' in v and v['rxR']<=0):
        raise ValueError('L, ACR, Q and available DCR must be positive')
    for k,g in p['geometry'].items():
        if g['value'] is None:continue
        if check_limits and not within(v[k],g['lower'],g['upper']):raise ValueError(k+' outside configured specification')
        if not g['sample'] and not math.isclose(v[k],g['value'],rel_tol=0,abs_tol=1e-10):raise ValueError(k+' is fixed in this scenario')
    s=p['simulation']
    for k,expected in [('k_used',s['k']),('QTx',s['QTx']),('freq',s['frequency_kHz'])]:
        if not math.isclose(v[k],expected,rel_tol=0,abs_tol=1e-10):raise ValueError(k+' scenario mismatch')
    expected=derived(v,v['rxL'],v['rxACR'],p,v.get('rxR'))
    for k in ['Qrx','coil_area','aspect_ratio','LQK_sim']+(['acr_dcr_ratio'] if 'rxR' in v else []):
        if not math.isclose(v[k],expected[k],rel_tol=1e-9,abs_tol=1e-9):raise ValueError(k+' inconsistent with source features')
    if ('rxR' in v and v['rxR']>v['rxACR']) or (check_limits and not valid_electrical(v,p)):
        raise ValueError('Electrical constraint failed')
    return v
def predict(folder,payload):
    folder=Path(folder);meta=read(folder/'metadata.json');p=read(folder/'profile.json')
    if meta['coil_model']!=p['coil_model'] or sha(folder/'profile.json')!=meta['profile_sha256'] or sha(folder/'model.json')!=meta['model_sha256']:
        raise ValueError('Model/profile identity or hash mismatch')
    v=validate_input(payload,p,check_limits=False)
    configured_bounds = {name: (rule['lower'], rule['upper'])
                         for name, rule in p['geometry'].items() if name in v}
    for name, key in [('rxL', 'L'), ('rxACR', 'ACR'), ('Qrx', 'Q'), ('rxR', 'DCR')]:
        if name in v:
            configured_bounds[name] = (p['electrical'][key+'_lower'], p['electrical'][key+'_upper'])
    outside_configured = [name for name, bounds in configured_bounds.items() if not within(v[name], *bounds)]
    # The profile contains the available specification summary and explicitly tagged assumptions.
    outside_specification = {
        name: {'value': v[name], 'lower': configured_bounds[name][0], 'upper': configured_bounds[name][1]}
        for name in outside_configured
        if p['geometry'].get(name, {}).get('kind') != 'assumed_ISO2768_m_linear_size_for_Ref'
    }
    np,Reg=dependencies();m=Reg();m.load_model(folder/'model.json')
    delta=float(m.predict(np.array([[v[k] for k in meta['features']]],dtype=float))[0])+meta['offset']
    formula=efficiency(v['k_used'],v['QTx'],v['Qrx']);corrected=formula+delta
    if not 0<=corrected<=100:raise ValueError('Unphysical prediction; do not silently clip')
    return {'coil_model':p['coil_model'],'version':p['version'],'formula_efficiency_percent':formula,'predicted_delta_pp':delta,
      'corrected_efficiency_percent':corrected,'data_kind':'synthetic_model_not_measured','actual_efficiency_validated':False,
      'outside_configured_ranges':outside_configured,
      'outside_specification_ranges':outside_specification,
      'outside_training_feature_ranges':[k for k in v if not within(v[k],*meta['limits'][k])],'input_snapshot':payload}
def make_report(folder,p,rows,importance,result):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    y=[r['synthetic_reference'] for r in rows];b=[r['formula'] for r in rows];z=[r['xgboost_corrected'] for r in rows]
    eb=[abs(a-c) for a,c in zip(y,b)];ez=[abs(a-c) for a,c in zip(y,z)]
    images=[]
    def save(name,fig):
        fig.tight_layout();fig.savefig(folder/(name+'.png'),dpi=140);plt.close(fig);images.append(name+'.png')
    def scatter(name,x,y,xlabel,ylabel):
        fig,ax=plt.subplots(figsize=(8,5));ax.scatter(x,y,s=17);lo=min(x+y);hi=max(x+y);ax.plot([lo,hi],[lo,hi],'r--');ax.set(xlabel=xlabel,ylabel=ylabel,title=name);save(name,fig)
    scatter('01_reference_vs_prediction',y,z,'Synthetic reference (%)','LOO corrected prediction (%)')
    fig,ax=plt.subplots(figsize=(12,5));ax.plot(eb,label='Formula');ax.plot(ez,label='XGBoost delta (LOO)');ax.set(xlabel='Sample index',ylabel='Absolute error (pp)');ax.legend();save('02_sample_errors',fig)
    scatter('03_delta_reference_vs_prediction',[r['delta_reference'] for r in rows],[r['delta_prediction'] for r in rows],'Synthetic delta (pp)','LOO predicted delta (pp)')
    fig,ax=plt.subplots(figsize=(8,5));ax.hist([c-a for a,c in zip(y,z)],bins=15);ax.axvline(0,color='r',linestyle='--');ax.set(xlabel='Prediction minus synthetic reference (pp)',ylabel='Count');save('04_signed_residual_histogram',fig)
    top=sorted(importance,key=lambda r:r['gain_fraction'],reverse=True)[:15][::-1]
    fig,ax=plt.subplots(figsize=(9,7));ax.barh([r['feature'] for r in top],[r['gain_fraction'] for r in top]);ax.set(xlabel='Normalized XGBoost gain (final all-sample model)');save('05_feature_importance',fig)
    fig,ax=plt.subplots(figsize=(8,5));ax.boxplot([eb,[abs(r['mean_delta_corrected']-r['synthetic_reference']) for r in rows],ez],tick_labels=['Formula','Mean delta (LOO)','XGBoost delta (LOO)']);ax.set(ylabel='Absolute error (pp)');save('06_error_boxplot',fig)
    scatter('07_error_comparison',eb,ez,'Formula absolute error (pp)','XGBoost absolute error (pp)')
    explanations=['越靠近紅色對角線，代表留一預測越接近模擬對照效率；橫軸不是實測值。',
      '逐筆比較公式與留一修正的絕對誤差，單位為百分點；可以找出哪筆較難預測。',
      '比較人工規則形成的差值與留一預測差值。隨機雜訊本來就不能被準確預知。',
      '帶正負號的殘差；集中在零附近表示偏差小，偏正為高估、偏負為低估。',
      '全量模型分裂使用的相對gain；只是此合成情境的模型依賴程度，不代表物理因果。rxL是電感µH；Qrx接收端Q；k_used假設耦合係數。固定或相關特徵可能為零。',
      '比較公式、訓練折平均差值與XGBoost差值三種方法的誤差分布。中線為中位數、箱體為中間50%資料；不是全量訓練內誤差。',
      '每個點比較同一筆兩種方法的誤差；在紅線下方表示XGBoost修正較好。']
    body=''.join('<h2>'+html.escape(name)+'</h2><img src="'+name+'"><p>'+text+'</p>' for name,text in zip(images,explanations))
    (folder/'report.html').write_text('<!doctype html><meta charset="utf-8"><title>'+p['coil_model']+' synthetic LOO report</title><style>body{font:17px sans-serif;max-width:1000px;margin:35px auto;line-height:1.7}img{max-width:100%}pre{white-space:pre-wrap}</style><h1>'+p['coil_model']+' 模擬差值模型</h1><p>全部為合成資料；沒有實測效率。不得以本報告宣稱產品準確度。</p><pre>'+html.escape(json.dumps(result,ensure_ascii=False,indent=2))+'</pre>'+body,encoding='utf-8')
def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    for action in ['generate','run']:
        cmd=sub.add_parser(action);cmd.add_argument('--coil',default='all');cmd.add_argument('--run-id',default=datetime.now().strftime('%Y%m%d-%H%M%S'));cmd.add_argument('--accept-assumptions',action='store_true')
    cmd=sub.add_parser('train');cmd.add_argument('--folder',required=True)
    cmd=sub.add_parser('predict');cmd.add_argument('--folder',required=True);cmd.add_argument('--input',required=True);cmd.add_argument('--output',required=True)
    sub.add_parser('list')
    args=parser.parse_args()
    if args.action=='list':print(json.dumps(read(HERE/'registry.json'),ensure_ascii=False,indent=2));return
    if args.action=='predict':write(args.output,predict(args.folder,read(args.input)));return
    if args.action=='train':print(json.dumps(train(args.folder),ensure_ascii=False,indent=2));return
    if not args.accept_assumptions:parser.error('Review profiles and README; then pass --accept-assumptions to explicitly enable synthetic scenarios')
    if not args.run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in args.run_id):parser.error('run-id allows letters, numbers, hyphen, underscore only')
    coils=read(HERE/'registry.json')['coil_models'] if args.coil=='all' else [args.coil]
    for coil in coils:
        folder=generate(coil,HERE/'runs'/args.run_id)
        print('Generated',folder,flush=True)
        if args.action=='run':print(json.dumps(train(folder),ensure_ascii=False),flush=True)
if __name__=='__main__':
    try:main()
    except (ValueError,RuntimeError,FileExistsError,KeyError) as e:print('ERROR:',e,file=sys.stderr);sys.exit(1)
