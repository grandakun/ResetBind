# -*- coding: utf-8 -*-
import maya.cmds as cmds
import traceback


def reskin_selected():
    sel = cmds.ls(sl=True, long=True)
    if not sel:
        cmds.warning("请先选择有蒙皮的模型或组")
        cmds.inViewMessage(amg='<span style="color:#FFcc00;">请先选择有蒙皮的模型或组</span>', pos='midCenter', fade=True, fadeStayTime=2000)
        return

    mesh_transforms = []
    for obj in sel:
        if cmds.objectType(obj) == 'mesh':
            obj = cmds.listRelatives(obj, parent=True, f=True)[0]
        shapes = []
        own_shapes = cmds.listRelatives(obj, shapes=True, f=True, type='mesh') or []
        shapes.extend(own_shapes)
        desc_shapes = cmds.listRelatives(obj, ad=True, f=True, type='mesh') or []
        shapes.extend(desc_shapes)
        for s in shapes:
            if cmds.getAttr(s + '.intermediateObject'):
                continue
            t = cmds.listRelatives(s, parent=True, f=True)[0]
            if t not in mesh_transforms:
                hist = cmds.listHistory(t) or []
                if cmds.ls(hist, type='skinCluster'):
                    mesh_transforms.append(t)

    if not mesh_transforms:
        cmds.warning("选择中没有找到带蒙皮的模型")
        cmds.inViewMessage(amg='<span style="color:#FFcc00;">选择中没有找到带蒙皮的模型</span>', pos='midCenter', fade=True, fadeStayTime=2000)
        return

    # 检测 BlendShape，有 BS 的不处理
    bs_names = []
    clean_transforms = []
    for obj in mesh_transforms:
        hist = cmds.listHistory(obj) or []
        bs_nodes = cmds.ls(hist, type='blendShape')
        if bs_nodes:
            bs_names.append(obj.split('|')[-1])
        else:
            clean_transforms.append(obj)

    if bs_names:
        msg = '<span style="color:#FFcc00;">含有BlendShape，跳过:\n{}</span>'.format(', '.join(bs_names))
        cmds.inViewMessage(amg=msg, pos='midCenter', fade=True, fadeStayTime=3000)
        cmds.warning('含有BlendShape，跳过: {}'.format(', '.join(bs_names)))

    if not clean_transforms:
        return

    success_count = 0
    success_names = []
    failed_names = []

    # 【优化 1】整批操作用 undo chunk 包裹,Ctrl+Z 一键回滚
    cmds.undoInfo(openChunk=True, chunkName='ResetBind')
    try:
        for obj in clean_transforms:
            short_name = obj.split('|')[-1]
            dup_long = None  # 提前声明,except 里要用
            try:
                # 【Bug 3 修复】reference 节点直接拒绝,避免后续 delete 失败留孤儿
                if cmds.referenceQuery(obj, isNodeReferenced=True):
                    failed_names.append(short_name)
                    print("[ResetBind] 失败: {} 是 reference 节点,不可删除".format(short_name))
                    continue

                # 【优化 4】采集 namespace,后面 rename 时带上
                short_with_ns = obj.split('|')[-1]
                namespace = short_with_ns.rsplit(':', 1)[0] if ':' in short_with_ns else ''
                short_no_ns = short_with_ns.split(':')[-1]

                # 记录大纲排序
                parent_node = cmds.listRelatives(obj, parent=True, f=True)
                orig_index = -1
                if parent_node:
                    siblings = cmds.listRelatives(parent_node[0], children=True, type='transform', f=True) or []
                else:
                    siblings = cmds.ls(assemblies=True, long=True) or []
                if obj in siblings:
                    orig_index = siblings.index(obj)

                history = cmds.listHistory(obj) or []
                old_sc = cmds.ls(history, type='skinCluster')[0]
                influences = cmds.skinCluster(old_sc, q=True, influence=True) or []

                # 读取旧蒙皮参数
                old_mi = cmds.getAttr(old_sc + '.maxInfluences')
                old_omi = cmds.getAttr(old_sc + '.maintainMaxInfluences')
                old_nw = cmds.getAttr(old_sc + '.normalizeWeights')
                old_sm = cmds.getAttr(old_sc + '.skinningMethod')

                dup = cmds.duplicate(obj, name=short_no_ns + '_reskin_tmp', renameChildren=True)[0]
                dup_long = cmds.ls(dup, long=True)[0]

                # 解锁变换属性
                for attr in ['tx', 'ty', 'tz', 'rx', 'ry', 'rz', 'sx', 'sy', 'sz']:
                    cmds.setAttr('{}.{}'.format(dup_long, attr), lock=False)

                # 清理子级 transform
                dup_children = cmds.listRelatives(dup_long, children=True, f=True, type='transform') or []
                if dup_children:
                    cmds.delete(dup_children)

                # 清理中间形状节点
                dup_shapes = cmds.listRelatives(dup_long, shapes=True, f=True) or []
                for s in dup_shapes:
                    if cmds.getAttr(s + '.intermediateObject'):
                        cmds.delete(s)

                dup_shapes = cmds.listRelatives(dup_long, shapes=True, f=True) or []
                if len(dup_shapes) != 1:
                    cmds.delete(dup_long)
                    failed_names.append(short_name)
                    continue

                # 【Bug 1 修复】先 unbind 副本上的所有 skinCluster,
                # 否则 makeIdentity 会污染 bindPreMatrix
                dup_hist = cmds.listHistory(dup_long, pruneDagObjects=True) or []
                for sc in cmds.ls(dup_hist, type='skinCluster'):
                    try:
                        cmds.skinCluster(sc, edit=True, unbind=True, unbindKeepHistory=False)
                    except Exception:
                        pass

                cmds.delete(dup_long, constructionHistory=True)
                dup_long = cmds.ls(dup, long=True)[0]

                # 冻结变换
                cmds.makeIdentity(dup_long, apply=True, translate=True, rotate=True, scale=True, normal=False)

                # 枢轴归零
                cmds.xform(dup_long, pivots=[0, 0, 0], worldSpace=True)

                # 用旧参数创建新蒙皮
                new_sc = cmds.skinCluster(
                    influences,
                    dup_long,
                    toSelectedBones=True,
                    bindMethod=0,
                    normalizeWeights=old_nw,
                    maximumInfluences=old_mi,
                    obeyMaxInfluences=old_omi,
                    skinMethod=old_sm,
                    removeUnusedInfluence=False
                )[0]

                # 【Bug 2 修复】移除 oneToOne,源/目标骨骼顺序不一致时会错位
                cmds.copySkinWeights(
                    sourceSkin=old_sc,
                    destinationSkin=new_sc,
                    noMirror=True,
                    surfaceAssociation='closestComponent',
                    influenceAssociation=['name', 'closestJoint']
                )

                # 【Bug 3 修复】删原对象失败时,显式删除副本回滚,不留孤儿
                try:
                    cmds.delete(obj)
                except Exception:
                    if dup_long and cmds.objExists(dup_long):
                        cmds.delete(dup_long)
                    raise

                # 【优化 4】rename 时带上 namespace
                target_name = '{}:{}'.format(namespace, short_no_ns) if namespace else short_no_ns
                final_name = cmds.rename(dup, target_name)

                # 恢复大纲排序
                if orig_index != -1:
                    final_long = cmds.ls(final_name, long=True)[0]
                    cmds.reorder(final_long, front=True)
                    if orig_index > 0:
                        cmds.reorder(final_long, relative=orig_index)

                success_count += 1
                success_names.append(short_name)

            except Exception as e:
                failed_names.append(short_name)
                # 【优化 5】失败时打印完整 traceback,方便定位
                print("=" * 60)
                print("[ResetBind] 失败: {} -> {}".format(short_name, str(e)))
                traceback.print_exc()
                print("=" * 60)
    finally:
        # 【优化 1】无论成功/失败,关闭 undo chunk
        cmds.undoInfo(closeChunk=True)

    lines = []
    if success_count == 1:
        lines.append('重置绑定姿态: {} 成功'.format(success_names[0]))
    elif success_count > 1:
        lines.append('重置绑定姿态 {} 个模型成功'.format(success_count))
    if failed_names:
        for name in failed_names:
            lines.append('<span style="color:#FFcc00;">重置失败: {}</span>'.format(name))
    if not lines and not bs_names:
        lines.append('没有模型被处理')

    msg = '\n'.join(lines)
    if msg:
        cmds.inViewMessage(amg=msg, pos='midCenter', fade=True, fadeStayTime=3000)


if __name__ == '__main__':
    reskin_selected()